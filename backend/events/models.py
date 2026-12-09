from datetime import timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


class Venue(models.Model):
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="venues"
    )
    name = models.CharField("название", max_length=200)
    address = models.TextField("адрес")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "площадка"
        verbose_name_plural = "площадки"

    def __str__(self):
        return self.name


class Room(models.Model):
    venue = models.ForeignKey(Venue, on_delete=models.PROTECT, related_name="rooms")
    name = models.CharField("название", max_length=100)
    capacity = models.PositiveIntegerField("вместимость")

    class Meta:
        verbose_name = "помещение"
        verbose_name_plural = "помещения"
        constraints = [
            models.CheckConstraint(
                condition=Q(capacity__gt=0), name="room_capacity_positive"
            ),
            models.UniqueConstraint(
                fields=["venue", "name"], name="room_venue_name_unique"
            ),
        ]

    def __str__(self):
        return f"{self.venue}: {self.name}"


class Event(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Черновик"
        PUBLISHED = "published", "Опубликовано"
        CANCELLED = "cancelled", "Отменено"
        COMPLETED = "completed", "Завершено"

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="events"
    )
    title = models.CharField("название", max_length=200)
    description = models.TextField("описание", blank=True)
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.DRAFT
    )
    timezone = models.CharField("часовой пояс", max_length=64, default="Europe/Moscow")
    starts_at = models.DateTimeField("начало")
    ends_at = models.DateTimeField("окончание")
    registration_opens_at = models.DateTimeField("открытие регистрации")
    registration_closes_at = models.DateTimeField("закрытие регистрации")
    checkin_opens_at = models.DateTimeField("открытие входа")
    capacity = models.PositiveIntegerField("лимит участников")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    published_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "мероприятие"
        verbose_name_plural = "мероприятия"
        indexes = [
            models.Index(fields=["status", "starts_at"], name="event_status_start_idx"),
            models.Index(
                fields=["owner", "created_at"], name="event_owner_created_idx"
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    status__in=["draft", "published", "cancelled", "completed"]
                ),
                name="event_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(capacity__gt=0), name="event_capacity_positive"
            ),
            models.CheckConstraint(
                condition=Q(starts_at__lt=F("ends_at")), name="event_dates_ordered"
            ),
            models.CheckConstraint(
                condition=Q(registration_opens_at__lt=F("registration_closes_at"))
                & Q(registration_closes_at__lte=F("starts_at")),
                name="event_registration_window",
            ),
            models.CheckConstraint(
                condition=Q(checkin_opens_at__lt=F("ends_at")),
                name="event_checkin_window",
            ),
        ]

    def clean(self):
        super().clean()
        errors = {}
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            errors["timezone"] = "Укажите действительный часовой пояс IANA."
        if self.starts_at and self.ends_at and self.starts_at >= self.ends_at:
            errors["ends_at"] = "Окончание должно быть позже начала."
        if (
            self.registration_opens_at
            and self.registration_closes_at
            and self.registration_opens_at >= self.registration_closes_at
        ):
            errors["registration_closes_at"] = (
                "Закрытие регистрации должно быть позже открытия."
            )
        if (
            self.registration_closes_at
            and self.starts_at
            and self.registration_closes_at > self.starts_at
        ):
            errors["registration_closes_at"] = (
                "Регистрация закрывается не позднее начала мероприятия."
            )
        if (
            self.checkin_opens_at
            and self.starts_at
            and self.checkin_opens_at != self.starts_at - timedelta(minutes=60)
        ):
            errors["checkin_opens_at"] = "Вход открывается за 60 минут до начала."
        if errors:
            raise ValidationError(errors)

    def __str__(self):
        return self.title


class EventRoom(models.Model):
    event = models.ForeignKey(
        Event, on_delete=models.PROTECT, related_name="event_rooms"
    )
    room = models.ForeignKey(Room, on_delete=models.PROTECT, related_name="assignments")
    name_snapshot = models.CharField(max_length=100)
    address_snapshot = models.TextField()
    capacity_snapshot = models.PositiveIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["event", "room"], name="event_room_unique"),
            models.CheckConstraint(
                condition=Q(capacity_snapshot__gt=0),
                name="event_room_capacity_positive",
            ),
        ]


class ProgramItem(models.Model):
    event = models.ForeignKey(Event, on_delete=models.PROTECT, related_name="program")
    event_room = models.ForeignKey(
        EventRoom, on_delete=models.PROTECT, related_name="program"
    )
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    speaker = models.CharField(max_length=200, blank=True)
    starts_at = models.DateTimeField()
    ends_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(starts_at__lt=F("ends_at")), name="program_dates_ordered"
            )
        ]
        indexes = [
            models.Index(
                fields=["event_room", "starts_at", "ends_at"],
                name="program_room_time_idx",
            )
        ]


class EventStaff(models.Model):
    event = models.ForeignKey(
        Event, on_delete=models.PROTECT, related_name="staff_assignments"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="event_assignments",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["event", "user"], name="event_staff_unique")
        ]


class Registration(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Участвует"
        CANCELLED = "cancelled", "Участие отменено"

    event = models.ForeignKey(
        Event, on_delete=models.PROTECT, related_name="registrations"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="registrations"
    )
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.ACTIVE
    )
    created_at = models.DateTimeField(auto_now_add=True)
    activated_at = models.DateTimeField()
    cancelled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "регистрация"
        verbose_name_plural = "регистрации"
        constraints = [
            models.UniqueConstraint(
                fields=["event", "user"], name="registration_event_user_unique"
            ),
            models.CheckConstraint(
                condition=Q(status__in=["active", "cancelled"]),
                name="registration_valid_status",
            ),
            models.CheckConstraint(
                condition=Q(status="active", cancelled_at__isnull=True)
                | Q(status="cancelled", cancelled_at__isnull=False),
                name="registration_cancel_time",
            ),
        ]
        indexes = [
            models.Index(
                fields=["event", "status"], name="registration_event_status_idx"
            ),
            models.Index(
                fields=["user", "created_at"], name="registration_user_created_idx"
            ),
        ]


class Ticket(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Действует"
        REVOKED = "revoked", "Отозван"

    registration = models.ForeignKey(
        Registration, on_delete=models.PROTECT, related_name="tickets"
    )
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.ACTIVE
    )
    token_digest = models.CharField(max_length=64, unique=True)
    token_ciphertext = models.TextField(null=True)
    token_key_version = models.CharField(max_length=32)
    issued_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "билет"
        verbose_name_plural = "билеты"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["active", "revoked"]),
                name="ticket_valid_status",
            ),
            models.UniqueConstraint(
                fields=["registration"],
                condition=Q(status="active"),
                name="ticket_one_active_registration",
            ),
            models.CheckConstraint(
                condition=Q(
                    status="active",
                    revoked_at__isnull=True,
                    token_ciphertext__isnull=False,
                )
                | Q(status="revoked", revoked_at__isnull=False),
                name="ticket_state_fields",
            ),
        ]


class CheckIn(models.Model):
    registration = models.OneToOneField(
        Registration, on_delete=models.PROTECT, related_name="checkin"
    )
    ticket = models.OneToOneField(
        Ticket, on_delete=models.PROTECT, related_name="checkin"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="confirmed_checkins",
    )
    checked_in_at = models.DateTimeField()

    class Meta:
        verbose_name = "посещение"
        verbose_name_plural = "посещения"


class ScanAttempt(models.Model):
    class Result(models.TextChoices):
        ACCEPTED = "accepted", "Вход подтверждён"
        ALREADY_CHECKED_IN = "already_checked_in", "Участник уже вошёл"
        INVALID_TICKET = "invalid_ticket", "Неверный билет"
        REVOKED_TICKET = "revoked_ticket", "Билет отозван"
        WRONG_EVENT = "wrong_event", "Другое мероприятие"
        CHECKIN_NOT_OPEN = "checkin_not_open", "Вход ещё не открыт"
        EVENT_CANCELLED = "event_cancelled", "Мероприятие отменено"
        EVENT_COMPLETED = "event_completed", "Мероприятие завершено"

    event = models.ForeignKey(
        Event, on_delete=models.PROTECT, related_name="scan_attempts"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="scan_attempts"
    )
    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.PROTECT,
        related_name="scan_attempts",
        null=True,
        blank=True,
    )
    result = models.CharField(max_length=32, choices=Result.choices)
    attempted_at = models.DateTimeField()
    request_id = models.UUIDField()

    class Meta:
        verbose_name = "проверка билета"
        verbose_name_plural = "проверки билетов"
        indexes = [
            models.Index(fields=["event", "attempted_at"], name="scan_event_time_idx"),
            models.Index(fields=["actor", "attempted_at"], name="scan_actor_time_idx"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    result__in=[
                        "accepted",
                        "already_checked_in",
                        "invalid_ticket",
                        "revoked_ticket",
                        "wrong_event",
                        "checkin_not_open",
                        "event_cancelled",
                        "event_completed",
                    ]
                ),
                name="scan_valid_result",
            )
        ]
