from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from accounts.models import User
from .models import CheckIn, EventStaff, Registration, ScanAttempt, Ticket
from .test_checkin import prepare
from .test_registrations import KEYS


@override_settings(TICKET_ENCRYPTION_KEYS=KEYS, TICKET_ACTIVE_KEY="test")
class JournalTests(TestCase):
    def setUp(self):
        prepare(self)

    def test_journal_is_owner_only_paginated_and_has_no_ticket_data(self):
        with patch("django.utils.timezone.now", return_value=self.now):
            for token in [self.token, self.token, "A" * 43]:
                self.staff_client.post(self.path, {"token": token}, format="json")
        path = f"/api/v1/events/{self.event.pk}/scan-attempts/"
        self.assertEqual(APIClient().get(path).status_code, 401)
        for client in [self.participant, self.staff_client]:
            self.assertEqual(client.get(path).status_code, 404)
        first = self.client.get(path + "?page_size=2")
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.data["count"], 3)
        self.assertIsNotNone(first.data["next"])
        self.assertEqual(
            [row["result"] for row in first.data["results"]],
            ["invalid_ticket", "already_checked_in"],
        )
        row = first.data["results"][0]
        self.assertEqual(
            set(row),
            {"id", "event_id", "actor", "result", "attempted_at", "request_id"},
        )
        self.assertEqual(row["actor"]["full_name"], self.staff.full_name)
        self.assertNotIn(self.token, str(first.data))
        self.assertNotIn(self.visitor.email, str(first.data))
        second = self.client.get(path + "?page_size=2&page=2")
        self.assertEqual(second.data["results"][0]["result"], "accepted")
        self.assertEqual(self.client.post(path, {}, format="json").status_code, 405)
        self.assertEqual(self.client.get(path + "?page_size=101").status_code, 400)


@override_settings(TICKET_ENCRYPTION_KEYS=KEYS, TICKET_ACTIVE_KEY="test")
class CheckInRaceTests(TransactionTestCase):
    def setUp(self):
        prepare(self)

    def race(self, other_user, other_method, other_path):
        barrier = Barrier(2)

        def request(args):
            user_id, method, path, body = args
            close_old_connections()
            try:
                client = APIClient()
                client.force_authenticate(User.objects.get(pk=user_id))
                barrier.wait(timeout=10)
                response = getattr(client, method)(path, body, format="json")
                return response.status_code, response.data
            finally:
                connections.close_all()

        with patch("django.utils.timezone.now", return_value=self.now):
            with ThreadPoolExecutor(max_workers=2) as pool:
                return list(
                    pool.map(
                        request,
                        [
                            (self.staff.pk, "post", self.path, {"token": self.token}),
                            (other_user.pk, other_method, other_path, {}),
                        ],
                    )
                )

    def test_participant_cancel_and_entry_have_sequential_outcome(self):
        scan, cancel = self.race(
            self.visitor,
            "post",
            f"/api/v1/registrations/{self.registration['id']}/cancel/",
        )
        if scan[0] == 201:
            self.assertEqual(cancel[0], 409, cancel)
            self.assertEqual(cancel[1]["code"], "already_checked_in")
            self.assertEqual(Registration.objects.get().status, "active")
            self.assertEqual(CheckIn.objects.count(), 1)
        else:
            self.assertEqual(scan[0], 409, scan)
            self.assertEqual(scan[1]["code"], "revoked_ticket")
            self.assertEqual(cancel[0], 200, cancel)
            self.assertEqual(CheckIn.objects.count(), 0)
            self.assertEqual(Ticket.objects.get().status, "revoked")
        self.assertEqual(ScanAttempt.objects.count(), 1)

    def test_event_cancel_and_entry_preserve_valid_history(self):
        scan, cancel = self.race(
            self.owner, "post", f"/api/v1/events/{self.event.pk}/cancel/"
        )
        self.assertEqual(cancel[0], 200, cancel)
        self.assertIn(scan[0], [201, 409], scan)
        if scan[0] == 409:
            self.assertEqual(scan[1]["code"], "event_cancelled")
        self.assertEqual(CheckIn.objects.count(), 1 if scan[0] == 201 else 0)
        self.assertEqual(ScanAttempt.objects.count(), 1)
        self.assertEqual(Registration.objects.get().status, "cancelled")
        self.assertEqual(Ticket.objects.get().status, "revoked")

    def test_staff_removal_and_entry_use_same_event_lock(self):
        scan, removed = self.race(
            self.owner,
            "delete",
            f"/api/v1/events/{self.event.pk}/staff/{self.assignment.pk}/",
        )
        self.assertEqual(removed[0], 204, removed)
        self.assertIn(scan[0], [201, 404], scan)
        self.assertEqual(CheckIn.objects.count(), 1 if scan[0] == 201 else 0)
        self.assertFalse(EventStaff.objects.filter(pk=self.assignment.pk).exists())
        response = self.staff_client.post(
            self.path, {"token": self.token}, format="json"
        )
        self.assertEqual(response.status_code, 404)
