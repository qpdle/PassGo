from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from django.contrib import admin
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import User
from .models import CheckIn, EventStaff, Registration, ScanAttempt, Ticket
from .test_registrations import KEYS, setup_event


def prepare(case):
    case.owner, case.visitor, case.client, case.event = setup_event()
    case.participant = APIClient()
    case.participant.force_authenticate(case.visitor)
    case.registration = case.participant.post(
        f"/api/v1/events/{case.event.pk}/registrations/", {}, format="json"
    ).data
    case.ticket_path = f"/api/v1/tickets/{case.registration['ticket_id']}/"
    case.token = case.participant.get(case.ticket_path).data["token"]
    case.path = f"/api/v1/events/{case.event.pk}/check-ins/"
    case.now = case.event.checkin_opens_at + timedelta(minutes=5)
    case.staff = User.objects.create_user(
        "entry@example.test", "Strong_entry_test37", full_name="Сотрудник входа"
    )
    case.assignment = EventStaff.objects.create(event=case.event, user=case.staff)
    case.staff_client = APIClient()
    case.staff_client.force_authenticate(case.staff)


@override_settings(TICKET_ENCRYPTION_KEYS=KEYS, TICKET_ACTIVE_KEY="test")
class CheckInTests(TestCase):
    def setUp(self):
        prepare(self)

    def scan(self, client=None, token=None, now=None):
        with patch("django.utils.timezone.now", return_value=now or self.now):
            return (client or self.staff_client).post(
                self.path, {"token": token or self.token}, format="json"
            )

    def test_first_and_repeat_share_one_visit_and_keep_separate_attempts(self):
        first = self.scan()
        second = self.scan(self.client, now=self.now + timedelta(seconds=3))
        self.assertEqual(first.status_code, 201, first.data)
        self.assertEqual(second.status_code, 200, second.data)
        self.assertEqual(first.data["result"], "accepted")
        self.assertEqual(second.data["result"], "already_checked_in")
        for field in ["check_in_id", "checked_in_at", "participant"]:
            self.assertEqual(first.data[field], second.data[field])
        self.assertNotEqual(first.data["request_id"], second.data["request_id"])
        self.assertEqual(CheckIn.objects.count(), 1)
        self.assertEqual(ScanAttempt.objects.count(), 2)
        self.assertEqual(
            first.data["participant"], {"full_name": self.visitor.full_name}
        )
        self.assertNotIn(self.token, str(first.data))
        self.assertNotIn(self.visitor.email, str(first.data))
        columns = {field.name for field in ScanAttempt._meta.fields}
        self.assertFalse(
            columns & {"token", "token_digest", "token_ciphertext", "email"}
        )
        self.assertIn("no-store", first["Cache-Control"])

    def test_unknown_and_malformed_codes(self):
        unknown = self.scan(token="A" * 43)
        self.assertEqual(unknown.status_code, 409)
        self.assertEqual(unknown.data["code"], "invalid_ticket")
        self.assertIsNone(ScanAttempt.objects.get().ticket_id)
        for payload in [
            {"token": "short"},
            {"token": "!" * 43},
            {"token": "A" * 44},
            {"token": 123},
            {"token": self.token, "extra": True},
            {},
        ]:
            response = self.staff_client.post(self.path, payload, format="json")
            self.assertEqual(response.status_code, 400, response.data)
        self.assertEqual(ScanAttempt.objects.count(), 1)
        self.assertFalse(CheckIn.objects.exists())

    def test_revoked_ticket_and_foreign_ticket(self):
        cancelled = self.participant.post(
            f"/api/v1/registrations/{self.registration['id']}/cancel/",
            {},
            format="json",
        )
        self.assertEqual(cancelled.status_code, 200)
        response = self.scan()
        self.assertEqual(response.data["code"], "revoked_ticket")
        from .test_api import event_input

        other_event = self.client.post(
            "/api/v1/events/", event_input(), format="json"
        ).data
        self.path = f"/api/v1/events/{other_event['id']}/check-ins/"
        # Чужой билет проверяем в опубликованном событии владельца.
        from .models import Event

        Event.objects.filter(pk=other_event["id"]).update(
            status="published", published_at=self.now
        )
        foreign = self.scan(self.client)
        self.assertEqual(foreign.data["code"], "wrong_event")
        self.assertIsNone(ScanAttempt.objects.latest("pk").ticket_id)
        self.assertNotIn(self.visitor.email, str(foreign.data))
        self.assertFalse(CheckIn.objects.exists())

    def test_window_is_inclusive_at_open_and_exclusive_at_end(self):
        early = self.scan(now=self.event.checkin_opens_at - timedelta(microseconds=1))
        self.assertEqual(early.data["code"], "checkin_not_open")
        self.assertEqual(self.scan(now=self.event.checkin_opens_at).status_code, 201)
        closed = self.scan(now=self.event.ends_at)
        self.assertEqual(closed.data["code"], "event_completed")
        self.assertEqual(CheckIn.objects.count(), 1)

    def test_reissued_ticket_rejects_old_code_and_accepts_new_code(self):
        response = self.participant.post(
            f"/api/v1/registrations/{self.registration['id']}/cancel/",
            {},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        renewed = self.participant.post(
            f"/api/v1/events/{self.event.pk}/registrations/", {}, format="json"
        )
        self.assertEqual(renewed.status_code, 200)
        self.assertNotEqual(renewed.data["ticket_id"], self.registration["ticket_id"])
        token = self.participant.get(
            f"/api/v1/tickets/{renewed.data['ticket_id']}/"
        ).data["token"]
        self.assertNotEqual(token, self.token)
        self.assertEqual(self.scan().data["code"], "revoked_ticket")
        self.assertEqual(self.scan(token=token).status_code, 201)
        self.assertEqual(CheckIn.objects.count(), 1)

    def test_event_states_block_entry_and_are_logged(self):
        for status, code in [
            ("draft", "checkin_not_open"),
            ("cancelled", "event_cancelled"),
            ("completed", "event_completed"),
        ]:
            self.event.status = status
            self.event.cancelled_at = self.now if status == "cancelled" else None
            self.event.save()
            response = self.scan(self.client)
            self.assertEqual(response.status_code, 409, response.data)
            self.assertEqual(response.data["code"], code)
        self.assertEqual(ScanAttempt.objects.count(), 3)
        self.assertFalse(CheckIn.objects.exists())

    def test_guest_participant_foreign_owner_and_revoked_staff(self):
        self.assertEqual(self.scan(APIClient()).status_code, 401)
        self.assertEqual(self.scan(self.participant).status_code, 404)
        stranger = User.objects.create_user(
            "stranger@example.test",
            "Strong_test_48",
            full_name="Посторонний организатор",
        )
        stranger_client = APIClient()
        stranger_client.force_authenticate(stranger)
        self.assertEqual(self.scan(stranger_client).status_code, 404)
        removed = self.client.delete(
            f"/api/v1/events/{self.event.pk}/staff/{self.assignment.pk}/"
        )
        self.assertEqual(removed.status_code, 204)
        self.assertEqual(self.scan().status_code, 404)
        self.assertFalse(ScanAttempt.objects.exists())
        self.assertEqual(self.scan(self.client).status_code, 201)

    def test_list_is_private_paginated_and_has_no_participants(self):
        path = "/api/v1/me/check-in-events/"
        self.assertEqual(APIClient().get(path).status_code, 401)
        self.assertEqual(self.participant.get(path).data["count"], 0)
        for client in [self.client, self.staff_client]:
            response = client.get(path + "?page_size=1")
            self.assertEqual(response.status_code, 200)
            row = response.data["results"][0]
            self.assertEqual(row["id"], str(self.event.pk))
            self.assertIn("checkin_opens_at", row)
            self.assertNotIn(self.visitor.email, str(row))
        self.event.status = "draft"
        self.event.save()
        self.assertEqual(self.staff_client.get(path).data["count"], 0)
        self.assertEqual(self.scan().status_code, 404)
        self.assertEqual(
            self.client.get(path).data["results"][0]["checkin_state"], "draft"
        )

    def test_session_requires_csrf(self):
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(self.staff)
        response = self.scan(client)
        self.assertEqual(response.status_code, 403)
        csrf = client.get("/api/v1/auth/csrf/").data["csrf_token"]
        with patch("django.utils.timezone.now", return_value=self.now):
            response = client.post(
                self.path, {"token": self.token}, format="json", HTTP_X_CSRFTOKEN=csrf
            )
        self.assertEqual(response.status_code, 201, response.data)

    @override_settings(CHECKIN_RATE_LIMIT=2)
    def test_limit_has_retry_after_and_resets(self):
        self.assertEqual(self.scan().status_code, 201)
        self.assertEqual(self.scan().status_code, 200)
        limited = self.scan()
        self.assertEqual(limited.status_code, 429)
        self.assertEqual(limited.data["code"], "rate_limited")
        self.assertGreater(int(limited["Retry-After"]), 0)
        self.assertEqual(ScanAttempt.objects.count(), 2)
        self.assertEqual(
            self.scan(now=self.now + timedelta(seconds=60)).status_code, 200
        )

    def test_checked_in_fields_and_cancellation_guard(self):
        entered = self.scan()
        expected = entered.data["checked_in_at"]
        for path, key in [
            ("/api/v1/me/registrations/", "results"),
            (f"/api/v1/events/{self.event.pk}/registrations/", "results"),
        ]:
            client = self.participant if path.startswith("/api/v1/me/") else self.client
            self.assertEqual(client.get(path).data[key][0]["checked_in_at"], expected)
        ticket = self.participant.get(self.ticket_path).data
        self.assertEqual(ticket["checked_in_at"], expected)
        self.assertIsNone(ticket["token"])
        with patch("django.utils.timezone.now", return_value=self.now):
            cancelled = self.participant.post(
                f"/api/v1/registrations/{self.registration['id']}/cancel/",
                {},
                format="json",
            )
        self.assertEqual(cancelled.data["code"], "already_checked_in")
        # После входа повторная запись не должна выдавать новый билет.
        repeated = self.participant.post(
            f"/api/v1/events/{self.event.pk}/registrations/", {}, format="json"
        )
        self.assertEqual(repeated.status_code, 409)
        self.assertEqual(repeated.data["code"], "already_checked_in")
        self.assertEqual(Ticket.objects.count(), 1)

    def test_event_cancel_preserves_visit_and_attempts(self):
        self.scan()
        response = self.client.post(
            f"/api/v1/events/{self.event.pk}/cancel/", {}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(CheckIn.objects.count(), 1)
        self.assertEqual(ScanAttempt.objects.count(), 1)
        self.assertEqual(Registration.objects.get().status, "cancelled")
        self.assertEqual(Ticket.objects.get().status, "revoked")
        self.assertEqual(self.scan().data["code"], "event_cancelled")

    def test_audit_failure_rolls_back_visit(self):
        with patch(
            "events.checkin_api.ScanAttempt.objects.create",
            side_effect=RuntimeError("Ошибка журнала"),
        ):
            self.assertEqual(self.scan().status_code, 500)
        self.assertFalse(CheckIn.objects.exists())
        self.assertFalse(ScanAttempt.objects.exists())
        self.assertEqual(self.scan().status_code, 201)

    def test_database_uniqueness_and_admin_read_only(self):
        self.scan()
        visit = CheckIn.objects.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            CheckIn.objects.create(
                registration=visit.registration,
                ticket=visit.ticket,
                actor=self.owner,
                checked_in_at=self.now,
            )
        for model in [CheckIn, ScanAttempt]:
            handler = admin.site._registry[model]
            self.assertFalse(handler.has_add_permission(None))
            self.assertFalse(handler.has_change_permission(None))
            self.assertFalse(handler.has_delete_permission(None))


@override_settings(TICKET_ENCRYPTION_KEYS=KEYS, TICKET_ACTIVE_KEY="test")
class ConcurrentCheckInTests(TransactionTestCase):
    def test_two_connections_confirm_exactly_one_entry(self):
        prepare(self)
        barrier = Barrier(2)

        def scan(user_id):
            close_old_connections()
            try:
                client = APIClient()
                client.force_authenticate(User.objects.get(pk=user_id))
                barrier.wait(timeout=10)
                response = client.post(self.path, {"token": self.token}, format="json")
                return response.status_code, response.data
            finally:
                connections.close_all()

        with patch("django.utils.timezone.now", return_value=self.now):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(scan, [self.owner.pk, self.staff.pk]))
        self.assertEqual(sorted(status for status, _ in results), [200, 201], results)
        self.assertEqual(results[0][1]["check_in_id"], results[1][1]["check_in_id"])
        self.assertEqual(results[0][1]["checked_in_at"], results[1][1]["checked_in_at"])
        self.assertEqual(CheckIn.objects.count(), 1)
        self.assertEqual(ScanAttempt.objects.count(), 2)
