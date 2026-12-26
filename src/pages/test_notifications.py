from datetime import timedelta
from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import User
from types import SimpleNamespace
from django.db import connection, transaction
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Subject
from archive.models import ApprovalRequest, Membership, Notification
from archive.services import create_archive
from . import workflow


class InboxTests(TestCase):
    def setUp(self):
        self.owner, self.junior, self.observer, self.outsider = [
            Subject.objects.create(user=User.objects.create_user(username=name),
                                   gender="W", first_name=name, last_name="К.")
            for name in ("owner", "junior", "observer", "outsider")
        ]
        self.archive = create_archive(title="Мой архив", description="", created_by=self.owner)
        self.other = create_archive(title="Другой архив", description="", created_by=self.outsider)
        self.holder = Membership.objects.create(
            archive=self.archive, subject=self.junior, role="junior")
        self.member = Membership.objects.create(
            archive=self.archive, subject=self.observer, role="observer")
        self.client.force_login(self.observer.user)

    def send(self):
        result = self.client.post(reverse("propose", args=[self.archive.pk, "guest"]),
                                  {"first_name": "Алёна", "last_name": "К.", "gender": "W"})
        self.assertEqual(result.status_code, 302)
        return ApprovalRequest.objects.latest("pk")

    def decide(self, req, action):
        return self.client.post(reverse("decide", args=[self.archive.pk, req.pk]),
                                {"action": action, "comment": "Решение принято"})

    def unread(self, expected):
        self.assertEqual(self.client.get(reverse("notification_count")).json(), {"unread": expected})

    def test_delivery_read_and_ownership(self):
        req = self.send()
        workflow.notify(req)
        self.assertEqual(Notification.objects.count(), 2)
        self.unread(0)
        note = self.holder.notifications.get()
        url = reverse("notification_open", args=[note.pk])
        self.assertEqual(self.client.post(url).status_code, 404)
        self.client.force_login(self.outsider.user)
        self.unread(0)
        self.assertNotContains(self.client.get("/notifications/"), "Мой архив")
        self.client.force_login(self.junior.user)
        self.assertContains(self.client.get("/"), "непрочитанных 1")
        self.assertContains(self.client.get("/notifications/?preview=1"), "Новый запрос")
        self.unread(1)
        self.assertEqual(self.client.get(url).status_code, 405)
        response = self.client.post(url)
        self.assertEqual(response.url, f"/archives/{self.archive.pk}/requests/#request-{req.pk}")
        self.assertContains(self.client.get(response.url), f'id="request-{req.pk}"')
        self.unread(0)
        self.client.force_login(self.owner.user)
        self.unread(1)
        self.assertEqual(self.decide(req, "approve").status_code, 302)
        self.unread(0)
        self.assertEqual(self.decide(req, "approve").status_code, 404)
        self.client.force_login(self.observer.user)
        self.unread(1)
        page = self.client.get("/notifications/")
        self.assertContains(page, "Запрос одобрен")
        self.assertContains(page, "Решение принято")

    def test_reject_and_retention(self):
        req = self.send()
        self.client.force_login(self.junior.user)
        self.decide(req, "reject")
        self.client.force_login(self.observer.user)
        self.unread(1)
        self.assertContains(self.client.get("/notifications/"), "Запрос отклонён")
        ApprovalRequest.objects.update(decided_at=timezone.now() - timedelta(days=31))
        workflow.purge()
        self.assertFalse(Notification.objects.exists())

    def test_read_all_and_access(self):
        for _ in range(2):
            self.send()
        self.client.force_login(self.owner.user)
        self.unread(2)
        result = self.client.post(reverse("notifications_read_all"), HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(result.json()["unread"], 0)
        self.client.force_login(self.junior.user)
        self.unread(2)
        note = self.holder.notifications.first()
        self.holder.status = "suspended"
        self.holder.save()
        self.unread(0)
        self.assertEqual(self.client.post(reverse("notification_open", args=[note.pk])).status_code, 404)
        self.holder.status, self.holder.role = "active", "observer"
        self.holder.save()
        self.unread(0)

    def test_withdraw_and_rollback(self):
        req = self.send()
        self.decide(req, "withdraw")
        self.unread(0)
        self.client.force_login(self.owner.user)
        self.unread(0)
        with self.assertRaises(RuntimeError), transaction.atomic():
            workflow.new_request(self.member, "guest", {})
            raise RuntimeError("Rollback")
        self.unread(0)

    def test_always_and_no_notification_for_direct_action(self):
        req = self.send()
        self.client.force_login(self.owner.user)
        self.decide(req, "always")
        self.client.force_login(self.observer.user)
        self.unread(1)
        self.send()
        self.assertEqual(ApprovalRequest.objects.count(), 1)
        self.unread(1)

    def test_guests_and_suspended_holder(self):
        self.holder.status = "suspended"
        self.holder.save()
        self.send()
        self.assertEqual(Notification.objects.count(), 1)
        self.client.logout()
        self.assertNotContains(self.client.get("/"), 'id="bell"')
        self.assertEqual(self.client.get("/notifications/").status_code, 302)
        self.assertEqual(self.client.get("/notifications/count/").status_code, 302)

    def test_pending_backfill(self):
        req = self.send()
        Notification.objects.all().delete()
        migration = import_module("archive.migrations.0017_notification")
        migration.pending_requests(apps, SimpleNamespace(connection=connection))
        self.assertEqual(req.notifications.count(), 2)
