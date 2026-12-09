from django.db import transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from config.api import ApiError, StrictSerializer, page_response
from .api import validated, visible_event
from .models import Event, Registration, Ticket
from .serializers import event_data, iso
from .ticket_crypto import new_ticket_data, read_ticket_token


def checked_in_at(registration):
    checkin = getattr(registration, "checkin", None)
    return getattr(checkin, "checked_in_at", None)


def registration_query():
    return Registration.objects.select_related(
        "event", "user", "checkin"
    ).prefetch_related(
        Prefetch(
            "tickets",
            queryset=Ticket.objects.order_by("-pk"),
            to_attr="ordered_tickets",
        )
    )


def registration_data(obj):
    tickets = getattr(obj, "ordered_tickets", None)
    ticket = tickets[0] if tickets else obj.tickets.order_by("-pk").first()
    return {
        "id": str(obj.pk),
        "event_id": str(obj.event_id),
        "user_id": str(obj.user_id),
        "status": obj.status,
        "created_at": iso(obj.created_at),
        "activated_at": iso(obj.activated_at),
        "cancelled_at": iso(obj.cancelled_at),
        "ticket_id": str(ticket.pk) if ticket else None,
        "checked_in_at": iso(checked_in_at(obj)),
        "event": event_data(obj.event),
    }


def attendee_data(obj):
    return {
        "registration_id": str(obj.pk),
        "user_id": str(obj.user_id),
        "full_name": obj.user.full_name,
        "email": obj.user.email,
        "status": obj.status,
        "created_at": iso(obj.created_at),
        "checked_in_at": iso(checked_in_at(obj)),
    }


def revoke_tickets(queryset, now):
    queryset.filter(status="active").update(
        status="revoked", revoked_at=now, token_ciphertext=None
    )


class EventRegistrations(APIView):
    def get(self, request, event_id):
        event = get_object_or_404(Event, pk=event_id, owner=request.user)
        return page_response(
            request,
            registration_query().filter(event=event).order_by("created_at", "pk"),
            attendee_data,
        )

    @transaction.atomic
    def post(self, request, event_id):
        validated(StrictSerializer, request)
        # Все операции с местами сначала блокируют мероприятие.
        event = get_object_or_404(
            Event.objects.select_for_update().filter(
                status__in=["published", "cancelled", "completed"]
            ),
            pk=event_id,
        )
        registration = Registration.objects.filter(
            event=event, user=request.user
        ).first()
        if event.status == "cancelled":
            raise ApiError("event_cancelled", "Мероприятие отменено.")
        if event.status != "published" or timezone.now() >= event.ends_at:
            raise ApiError("registration_closed", "Регистрация на мероприятие закрыта.")
        if registration and checked_in_at(registration):
            raise ApiError(
                "already_checked_in",
                "После фактического входа повторная регистрация недоступна.",
            )
        if registration and registration.status == "active":
            return Response(registration_data(registration))
        now = timezone.now()
        if now < event.registration_opens_at:
            raise ApiError("registration_not_open", "Регистрация ещё не открыта.")
        if now >= event.registration_closes_at:
            raise ApiError("registration_closed", "Регистрация на мероприятие закрыта.")
        if event.registrations.filter(status="active").count() >= event.capacity:
            raise ApiError("event_full", "Свободных мест больше нет.")
        ticket_fields = new_ticket_data()
        created = registration is None
        if created:
            registration = Registration.objects.create(
                event=event, user=request.user, activated_at=now
            )
        else:
            (
                registration.status,
                registration.cancelled_at,
                registration.activated_at,
            ) = "active", None, now
            registration.save()
        Ticket.objects.create(registration=registration, **ticket_fields)
        return Response(registration_data(registration), status=201 if created else 200)


class MyEventRegistration(APIView):
    def get(self, request, event_id):
        event = visible_event(request, event_id)
        registration = (
            registration_query().filter(event=event, user=request.user).first()
        )
        return Response(
            {"registration": registration_data(registration) if registration else None}
        )


class MyRegistrations(APIView):
    def get(self, request):
        return page_response(
            request,
            registration_query()
            .filter(user=request.user)
            .order_by("-created_at", "-pk"),
            registration_data,
        )


class RegistrationCancel(APIView):
    @transaction.atomic
    def post(self, request, registration_id):
        validated(StrictSerializer, request)
        target = get_object_or_404(Registration, pk=registration_id, user=request.user)
        event = Event.objects.select_for_update().get(pk=target.event_id)
        registration = Registration.objects.select_related("event").get(pk=target.pk)
        if registration.status == "cancelled":
            return Response(registration_data(registration))
        if checked_in_at(registration):
            raise ApiError(
                "already_checked_in",
                "После фактического входа отменить участие нельзя.",
            )
        now = timezone.now()
        if now >= event.starts_at:
            raise ApiError(
                "cancellation_closed",
                "Отменить участие можно только до начала мероприятия.",
            )
        revoke_tickets(registration.tickets.all(), now)
        registration.status, registration.cancelled_at = "cancelled", now
        registration.save()
        return Response(registration_data(registration))


class TicketDetail(APIView):
    def get(self, request, ticket_id):
        ticket = get_object_or_404(
            Ticket.objects.select_related(
                "registration__event", "registration__checkin"
            ),
            pk=ticket_id,
            registration__user=request.user,
        )
        registration = ticket.registration
        event = registration.event
        usable = (
            ticket.status == "active"
            and registration.status == "active"
            and event.status == "published"
            and timezone.now() < event.ends_at
            and not checked_in_at(registration)
        )
        return Response(
            {
                "id": str(ticket.pk),
                "registration_id": str(registration.pk),
                "event_id": str(event.pk),
                "status": ticket.status,
                "token": read_ticket_token(ticket) if usable else None,
                "issued_at": iso(ticket.issued_at),
                "revoked_at": iso(ticket.revoked_at),
                "checked_in_at": iso(checked_in_at(registration)),
                "event": event_data(event),
                "registration_status": registration.status,
                "locations": list(
                    event.event_rooms.order_by("pk").values(
                        "name_snapshot", "address_snapshot"
                    )
                ),
            }
        )
