from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from cryptography.fernet import Fernet
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from accounts.models import User
from .models import Event, EventRoom, EventStaff, Registration, Ticket
from .test_api import fixtures
from .ticket_crypto import new_ticket_data

KEYS = {"test": Fernet.generate_key().decode()}


def setup_event():
    owner, other, venue, rooms, client, data = fixtures()
    event = Event.objects.get(pk=data["id"])
    now = timezone.now()
    event.starts_at = now + timedelta(days=2)
    event.ends_at = now + timedelta(days=2, hours=5)
    event.registration_opens_at = now - timedelta(days=1)
    event.registration_closes_at = now + timedelta(days=1)
    event.checkin_opens_at = event.starts_at - timedelta(hours=1)
    event.status, event.published_at, event.capacity = "published", now, 2
    event.save()
    EventRoom.objects.create(
        event=event,
        room=rooms[0],
        name_snapshot=rooms[0].name,
        address_snapshot=venue.address,
        capacity_snapshot=60,
    )
    return owner, other, client, event


@override_settings(TICKET_ENCRYPTION_KEYS=KEYS, TICKET_ACTIVE_KEY="test")
class RegistrationTests(TestCase):
    def setUp(self):
        self.owner, self.other, self.client, self.event = setup_event()
        self.path = f"/api/v1/events/{self.event.pk}/registrations/"
        self.other_client = APIClient()
        self.other_client.force_authenticate(self.other)

    def register(self, client=None):
        response = (client or self.client).post(self.path, {}, format="json")
        self.assertIn(response.status_code, [200, 201], response.data)
        return response.data

    def ticket(self, registration, client=None):
        return (client or self.client).get(
            f"/api/v1/tickets/{registration['ticket_id']}/"
        )

    def cancel(self, registration, client=None):
        return (client or self.client).post(
            f"/api/v1/registrations/{registration['id']}/cancel/", {}, format="json"
        )

    def test_registration_ticket_and_refresh(self):
        reg = self.register()
        ticket = self.ticket(reg)
        self.assertEqual(ticket.status_code, 200)
        token = ticket.data["token"]
        self.assertRegex(token, r"^[A-Za-z0-9_-]{43}$")
        self.assertEqual(token, self.ticket(reg).data["token"])
        stored = Ticket.objects.get(pk=reg["ticket_id"])
        self.assertNotIn(token, stored.token_ciphertext)
        self.assertNotEqual(token, stored.token_digest)
        self.assertEqual(
            self.client.get("/api/v1/me/registrations/").data["results"][0][
                "ticket_id"
            ],
            reg["ticket_id"],
        )
        self.assertEqual(
            self.client.get(f"/api/v1/events/{self.event.pk}/my-registration/").data[
                "registration"
            ]["id"],
            reg["id"],
        )

    def test_repeat_does_not_use_another_seat(self):
        first, second = self.register(), self.register()
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(first["ticket_id"], second["ticket_id"])
        self.assertEqual(Registration.objects.count(), 1)
        self.assertEqual(Ticket.objects.count(), 1)

    def test_full_event_allows_existing_registration_only(self):
        self.event.capacity = 1
        self.event.save()
        self.register()
        response = self.other_client.post(self.path, {}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "event_full")
        self.register()

    def test_boundaries_of_registration_window(self):
        with patch(
            "django.utils.timezone.now",
            return_value=self.event.registration_opens_at - timedelta(microseconds=1),
        ):
            self.assertEqual(
                self.client.post(self.path, {}, format="json").data["code"],
                "registration_not_open",
            )
        with patch(
            "django.utils.timezone.now", return_value=self.event.registration_opens_at
        ):
            reg = self.register()
        with patch(
            "django.utils.timezone.now", return_value=self.event.registration_closes_at
        ):
            self.assertEqual(
                self.other_client.post(self.path, {}, format="json").data["code"],
                "registration_closed",
            )
            self.assertEqual(self.register()["id"], reg["id"])

    def test_draft_cancelled_and_completed(self):
        for status, expected in [
            ("draft", 404),
            ("cancelled", 409),
            ("completed", 409),
        ]:
            self.event.status = status
            self.event.save()
            self.assertEqual(
                self.client.post(self.path, {}, format="json").status_code, expected
            )

    def test_expired_published_event(self):
        with patch("django.utils.timezone.now", return_value=self.event.ends_at):
            self.assertEqual(
                self.client.post(self.path, {}, format="json").data["code"],
                "registration_closed",
            )

    def test_cancel_and_register_again_issues_new_token(self):
        first = self.register()
        token = self.ticket(first).data["token"]
        self.assertEqual(self.cancel(first).status_code, 200)
        self.assertEqual(self.cancel(first).status_code, 200)
        old = self.ticket(first).data
        self.assertEqual(old["status"], "revoked")
        self.assertIsNone(old["token"])
        second = self.register()
        self.assertEqual(first["id"], second["id"])
        self.assertNotEqual(first["ticket_id"], second["ticket_id"])
        self.assertNotEqual(token, self.ticket(second).data["token"])
        self.assertIsNone(Ticket.objects.get(pk=first["ticket_id"]).token_ciphertext)
        self.assertEqual(Ticket.objects.filter(status="active").count(), 1)

    def test_cancel_releases_last_place(self):
        self.event.capacity = 1
        self.event.save()
        first = self.register()
        self.cancel(first)
        self.register(self.other_client)
        self.assertEqual(Registration.objects.filter(status="active").count(), 1)

    def test_cannot_cancel_at_start(self):
        reg = self.register()
        with patch("django.utils.timezone.now", return_value=self.event.starts_at):
            response = self.cancel(reg)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.data["code"], "cancellation_closed")
        self.assertEqual(Registration.objects.get(pk=reg["id"]).status, "active")

    def test_checkin_guard_for_next_sprint(self):
        reg = self.register()
        with patch(
            "events.registration_api.checked_in_at", return_value=timezone.now()
        ):
            self.assertEqual(self.cancel(reg).data["code"], "already_checked_in")
        self.cancel(reg)
        with patch(
            "events.registration_api.checked_in_at", return_value=timezone.now()
        ):
            self.assertEqual(
                self.client.post(self.path, {}, format="json").data["code"],
                "already_checked_in",
            )

    def test_event_cancel_revokes_all_tickets_and_repeats_safely(self):
        first, second = self.register(), self.register(self.other_client)
        for _ in range(2):
            response = self.client.post(
                f"/api/v1/events/{self.event.pk}/cancel/", {}, format="json"
            )
            self.assertEqual(response.status_code, 200)
        self.assertEqual(Registration.objects.filter(status="active").count(), 0)
        self.assertEqual(Ticket.objects.filter(status="active").count(), 0)
        self.assertIsNone(self.ticket(first).data["token"])
        self.assertIsNone(self.ticket(second, self.other_client).data["token"])

    def test_cancelling_event_rolls_back_when_revoke_fails(self):
        reg = self.register()
        with patch(
            "events.registration_api.revoke_tickets",
            side_effect=RuntimeError("Тестовый сбой"),
        ):
            response = self.client.post(
                f"/api/v1/events/{self.event.pk}/cancel/", {}, format="json"
            )
        self.assertEqual(response.status_code, 500)
        self.event.refresh_from_db()
        self.assertEqual(self.event.status, "published")
        self.assertEqual(Registration.objects.get(pk=reg["id"]).status, "active")

    def test_ticket_failure_does_not_take_a_place(self):
        with patch(
            "events.registration_api.Ticket.objects.create",
            side_effect=RuntimeError("Тестовый сбой"),
        ):
            self.assertEqual(
                self.client.post(self.path, {}, format="json").status_code, 500
            )
        self.assertEqual(Registration.objects.count(), 0)

    def test_reactivation_failure_keeps_cancelled_registration(self):
        reg = self.register()
        self.cancel(reg)
        with patch(
            "events.registration_api.Ticket.objects.create",
            side_effect=RuntimeError("Тестовый сбой"),
        ):
            self.assertEqual(
                self.client.post(self.path, {}, format="json").status_code, 500
            )
        self.assertEqual(Registration.objects.get(pk=reg["id"]).status, "cancelled")
        self.assertEqual(Ticket.objects.filter(status="active").count(), 0)

    def test_missing_key_does_not_create_registration(self):
        with override_settings(TICKET_ENCRYPTION_KEYS={}):
            response = self.client.post(self.path, {}, format="json")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.data["code"], "ticket_key_unavailable")
        self.assertEqual(Registration.objects.count(), 0)

    def test_wrong_missing_or_tampered_key_returns_safe_error(self):
        reg = self.register()
        for keys in [{}, {"test": Fernet.generate_key().decode()}, {"test": "не ключ"}]:
            with override_settings(TICKET_ENCRYPTION_KEYS=keys):
                response = self.ticket(reg)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(
                    set(response.data),
                    {"code", "message", "field_errors", "request_id"},
                )
        Ticket.objects.filter(pk=reg["ticket_id"]).update(token_ciphertext="broken")
        self.assertEqual(self.ticket(reg).status_code, 503)

    def test_key_rotation_keeps_old_ticket_readable(self):
        first = self.register()
        old_token = self.ticket(first).data["token"]
        keys = {**KEYS, "next": Fernet.generate_key().decode()}
        with override_settings(TICKET_ENCRYPTION_KEYS=keys, TICKET_ACTIVE_KEY="next"):
            self.assertEqual(self.ticket(first).data["token"], old_token)
            reg = self.register(self.other_client)
            self.assertEqual(
                Ticket.objects.get(pk=reg["ticket_id"]).token_key_version, "next"
            )

    def test_ticket_is_private_even_from_organizer_and_staff(self):
        reg = self.register(self.other_client)
        EventStaff.objects.create(event=self.event, user=self.owner)
        self.assertEqual(self.ticket(reg).status_code, 404)
        self.assertEqual(self.cancel(reg).status_code, 404)
        self.assertIsNone(
            self.client.get(f"/api/v1/events/{self.event.pk}/my-registration/").data[
                "registration"
            ]
        )

    def test_guest_and_csrf(self):
        guest = APIClient()
        for path in [
            self.path,
            "/api/v1/me/registrations/",
            f"/api/v1/events/{self.event.pk}/my-registration/",
            "/api/v1/tickets/1/",
        ]:
            self.assertEqual(guest.get(path).status_code, 401)
        self.assertEqual(guest.post(self.path, {}, format="json").status_code, 401)
        session = APIClient(enforce_csrf_checks=True)
        session.force_login(self.other)
        self.assertEqual(session.post(self.path, {}, format="json").status_code, 403)
        csrf = session.get("/api/v1/auth/csrf/").data["csrf_token"]
        self.assertEqual(
            session.post(
                self.path, {}, format="json", HTTP_X_CSRFTOKEN=csrf
            ).status_code,
            201,
        )

    def test_lists_rights_pagination_and_no_tokens(self):
        self.register()
        self.register(self.other_client)
        self.assertEqual(self.other_client.get(self.path).status_code, 404)
        EventStaff.objects.create(event=self.event, user=self.other)
        self.assertEqual(self.other_client.get(self.path).status_code, 404)
        rows = self.client.get(self.path + "?page_size=1").data
        self.assertEqual(rows["count"], 2)
        self.assertIsNotNone(rows["next"])
        self.assertEqual(
            set(rows["results"][0]),
            {
                "registration_id",
                "user_id",
                "full_name",
                "email",
                "status",
                "created_at",
                "checked_in_at",
            },
        )
        mine = self.other_client.get("/api/v1/me/registrations/").data
        self.assertEqual(mine["count"], 1)
        self.assertNotIn("token", str(mine))
        self.assertEqual(self.client.get(self.path + "?page_size=101").status_code, 400)

    def test_public_availability_and_no_personal_data(self):
        self.register()
        guest = APIClient()
        response = guest.get(f"/api/v1/events/{self.event.pk}/")
        self.assertEqual(response.data["registration_state"], "open")
        self.assertEqual(response.data["available_places"], 1)
        self.assertNotIn(self.owner.email, str(response.data))
        self.register(self.other_client)
        self.assertEqual(
            guest.get(f"/api/v1/events/{self.event.pk}/").data["registration_state"],
            "full",
        )

    def test_cannot_reduce_capacity_below_participants(self):
        self.register()
        self.register(self.other_client)
        response = self.client.patch(
            f"/api/v1/events/{self.event.pk}/", {"capacity": 1}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.event.refresh_from_db()
        self.assertEqual(self.event.capacity, 2)

    def test_database_constraints(self):
        reg = self.register()
        registration = Registration.objects.get(pk=reg["id"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            Registration.objects.create(
                event=self.event, user=self.owner, activated_at=timezone.now()
            )
        with self.assertRaises(IntegrityError), transaction.atomic():
            Ticket.objects.create(registration=registration, **new_ticket_data())

    def test_unknown_fields_are_rejected(self):
        response = self.client.post(
            self.path, {"user_id": str(self.other.pk)}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Registration.objects.count(), 0)

    def test_no_registration_returns_valid_json(self):
        response = self.client.get(f"/api/v1/events/{self.event.pk}/my-registration/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"registration": None})

    def test_empty_list(self):
        self.assertEqual(self.client.get(self.path).data["results"], [])
        self.assertEqual(
            self.client.get("/api/v1/me/registrations/").data["results"], []
        )

    def test_api_responses_cannot_be_cached(self):
        reg = self.register()
        self.assertEqual(self.ticket(reg)["Cache-Control"], "no-store")


@override_settings(TICKET_ENCRYPTION_KEYS=KEYS, TICKET_ACTIVE_KEY="test")
class RegistrationConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.owner, self.other, self.client, self.event = setup_event()
        self.event.capacity = 1
        self.event.save()
        self.path = f"/api/v1/events/{self.event.pk}/registrations/"

    def run_pair(self, users):
        barrier = Barrier(2)
        path = self.path

        def register(user_id):
            close_old_connections()
            try:
                client = APIClient()
                client.force_authenticate(User.objects.get(pk=user_id))
                barrier.wait(timeout=15)
                response = client.post(path, {}, format="json")
                return response.status_code, response.data
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(register, users))

    def test_two_users_for_last_place(self):
        results = self.run_pair([self.owner.pk, self.other.pk])
        self.assertEqual(sorted(status for status, _ in results), [201, 409])
        self.assertEqual(Registration.objects.filter(status="active").count(), 1)
        self.assertEqual(Ticket.objects.filter(status="active").count(), 1)

    def test_same_user_double_request(self):
        results = self.run_pair([self.owner.pk, self.owner.pk])
        self.assertEqual(sorted(status for status, _ in results), [200, 201])
        self.assertEqual(results[0][1]["ticket_id"], results[1][1]["ticket_id"])
        self.assertEqual(Registration.objects.count(), 1)
        self.assertEqual(Ticket.objects.count(), 1)
