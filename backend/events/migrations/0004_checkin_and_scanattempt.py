# Посещения и журнал проверок билетов.

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("events", "0003_registrations_and_tickets"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="CheckIn",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("checked_in_at", models.DateTimeField()),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="confirmed_checkins",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "registration",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="checkin",
                        to="events.registration",
                    ),
                ),
                (
                    "ticket",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="checkin",
                        to="events.ticket",
                    ),
                ),
            ],
            options={
                "verbose_name": "посещение",
                "verbose_name_plural": "посещения",
            },
        ),
        migrations.CreateModel(
            name="ScanAttempt",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "result",
                    models.CharField(
                        choices=[
                            ("accepted", "Вход подтверждён"),
                            ("already_checked_in", "Участник уже вошёл"),
                            ("invalid_ticket", "Неверный билет"),
                            ("revoked_ticket", "Билет отозван"),
                            ("wrong_event", "Другое мероприятие"),
                            ("checkin_not_open", "Вход ещё не открыт"),
                            ("event_cancelled", "Мероприятие отменено"),
                            ("event_completed", "Мероприятие завершено"),
                        ],
                        max_length=32,
                    ),
                ),
                ("attempted_at", models.DateTimeField()),
                ("request_id", models.UUIDField()),
                (
                    "actor",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="scan_attempts",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "event",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="scan_attempts",
                        to="events.event",
                    ),
                ),
                (
                    "ticket",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="scan_attempts",
                        to="events.ticket",
                    ),
                ),
            ],
            options={
                "verbose_name": "проверка билета",
                "verbose_name_plural": "проверки билетов",
                "indexes": [
                    models.Index(
                        fields=["event", "attempted_at"], name="scan_event_time_idx"
                    ),
                    models.Index(
                        fields=["actor", "attempted_at"], name="scan_actor_time_idx"
                    ),
                ],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            (
                                "result__in",
                                [
                                    "accepted",
                                    "already_checked_in",
                                    "invalid_ticket",
                                    "revoked_ticket",
                                    "wrong_event",
                                    "checkin_not_open",
                                    "event_cancelled",
                                    "event_completed",
                                ],
                            )
                        ),
                        name="scan_valid_result",
                    )
                ],
            },
        ),
    ]
