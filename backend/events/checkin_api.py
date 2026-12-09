import hashlib
import hmac
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import AuthRateLimit
from config.api import StrictSerializer, error_body, page_response
from .api import validated
from .models import CheckIn, Event, EventStaff, Registration, ScanAttempt, Ticket
from .serializers import iso


class CheckInInput(StrictSerializer):
    token = serializers.RegexField(
        r"^[A-Za-z0-9_-]{43}$", min_length=43, max_length=43, write_only=True
    )

    def validate_token(self, value):
        if not isinstance(self.initial_data.get("token"), str):
            raise serializers.ValidationError("Передайте код билета строкой.")
        return value


def entry_events(user):
    return Event.objects.filter(
        Q(owner=user) | Q(staff_assignments__user=user) & ~Q(status="draft")
    ).distinct()


def entry_event_data(event):
    now = timezone.now()
    state = "open"
    status = event.status
    if status == "cancelled":
        state = "cancelled"
    elif status == "draft":
        state = "draft"
    elif status == "completed" or now >= event.ends_at:
        state, status = "closed", "completed" if status == "published" else status
    elif now < event.checkin_opens_at:
        state = "not_open"
    return {
        "id": str(event.pk),
        "title": event.title,
        "timezone": event.timezone,
        "status": status,
        "starts_at": iso(event.starts_at),
        "ends_at": iso(event.ends_at),
        "checkin_opens_at": iso(event.checkin_opens_at),
        "checkin_state": state,
    }


class MyCheckInEvents(APIView):
    def get(self, request):
        return page_response(
            request,
            entry_events(request.user).order_by("-starts_at", "-pk"),
            entry_event_data,
        )


class EventScanAttempts(APIView):
    def get(self, request, event_id):
        event = get_object_or_404(Event, pk=event_id, owner=request.user)
        return page_response(
            request,
            ScanAttempt.objects.filter(event=event)
            .select_related("actor")
            .order_by("-attempted_at", "-pk"),
            lambda attempt: {
                "id": str(attempt.pk),
                "event_id": str(attempt.event_id),
                "actor": {
                    "id": str(attempt.actor_id),
                    "full_name": attempt.actor.full_name,
                },
                "result": attempt.result,
                "attempted_at": iso(attempt.attempted_at),
                "request_id": str(attempt.request_id),
            },
        )


def consume_attempt(user, now):
    # Счётчик общий для всех мероприятий сотрудника и всех процессов сервера.
    digest = hmac.new(
        settings.SECRET_KEY.encode(), f"checkin:{user.pk}".encode(), hashlib.sha256
    ).hexdigest()
    AuthRateLimit.objects.get_or_create(key=digest, defaults={"started_at": now})
    row = AuthRateLimit.objects.select_for_update().get(pk=digest)
    if now >= row.started_at + timedelta(seconds=60):
        row.started_at, row.attempts = now, 0
    if row.attempts >= settings.CHECKIN_RATE_LIMIT:
        return max(
            1, int((row.started_at + timedelta(seconds=60) - now).total_seconds()) + 1
        )
    row.attempts += 1
    row.save(update_fields=["started_at", "attempts"])
    return None


MESSAGES = {
    "invalid_ticket": "Билет не найден. Проверьте код.",
    "revoked_ticket": "Билет отозван или участие отменено.",
    "wrong_event": "Этот билет относится к другому мероприятию.",
    "checkin_not_open": "Вход на мероприятие ещё не открыт.",
    "event_cancelled": "Мероприятие отменено. Вход запрещён.",
    "event_completed": "Мероприятие завершено. Вход закрыт.",
}


class ConfirmCheckIn(APIView):
    @transaction.atomic
    def post(self, request, event_id):
        # Порядок блокировок совпадает с регистрацией и отменой участия.
        event = get_object_or_404(Event.objects.select_for_update(), pk=event_id)
        if event.owner_id != request.user.pk and (
            event.status == "draft"
            or not EventStaff.objects.filter(event=event, user=request.user).exists()
        ):
            from rest_framework.exceptions import NotFound

            raise NotFound()
        data = validated(CheckInInput, request)
        now = timezone.now()
        wait = consume_attempt(request.user, now)
        if wait:
            return Response(
                error_body(
                    request,
                    "rate_limited",
                    "Слишком много проверок. Подождите и повторите запрос.",
                ),
                status=429,
                headers={"Retry-After": str(wait)},
            )
        request_id = uuid.UUID(str(getattr(request, "request_id", uuid.uuid4())))

        def attempt(result, ticket=None):
            ScanAttempt.objects.create(
                event=event,
                actor=request.user,
                ticket=ticket,
                result=result,
                attempted_at=now,
                request_id=request_id,
            )

        def reject(result, ticket=None):
            attempt(result, ticket)
            # Возвращаем ответ внутри транзакции, чтобы сохранить отказ в журнале.
            return Response(error_body(request, result, MESSAGES[result]), status=409)

        if event.status == "cancelled":
            return reject("event_cancelled")
        if event.status == "completed" or now >= event.ends_at:
            return reject("event_completed")
        if event.status == "draft":
            return reject("checkin_not_open")
        digest = hashlib.sha256(data["token"].encode()).hexdigest()
        candidate = (
            Ticket.objects.select_related("registration")
            .filter(token_digest=digest)
            .first()
        )
        if candidate is None:
            return reject("invalid_ticket")
        if candidate.registration.event_id != event.pk:
            return reject("wrong_event")
        registration = Registration.objects.select_for_update().get(
            pk=candidate.registration_id
        )
        ticket = Ticket.objects.select_for_update().get(pk=candidate.pk)
        if ticket.status != "active" or registration.status != "active":
            return reject("revoked_ticket", ticket)
        if now < event.checkin_opens_at:
            return reject("checkin_not_open", ticket)
        checkin = CheckIn.objects.filter(registration=registration).first()
        created = checkin is None
        if created:
            checkin = CheckIn.objects.create(
                registration=registration,
                ticket=ticket,
                actor=request.user,
                checked_in_at=now,
            )
        result = "accepted" if created else "already_checked_in"
        attempt(result, ticket)
        return Response(
            {
                "result": result,
                "check_in_id": str(checkin.pk),
                "checked_in_at": iso(checkin.checked_in_at),
                "participant": {"full_name": registration.user.full_name},
                "request_id": str(request_id),
            },
            status=201 if created else 200,
        )
