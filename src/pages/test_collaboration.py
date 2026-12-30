import tempfile
from datetime import timedelta
from urllib.parse import urlsplit

from django.contrib.auth.models import User
from django.core import mail
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Subject
from archive.models import (ApprovalRequest, Artifact, AuditLog, Invitation, Media, Membership,
                            Object, StandingPermission, Transcript, Visualization)
from archive.services import create_archive
from .test_editor import photo


class CollaborationTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        ctx = self.settings(MEDIA_ROOT=folder.name, RLL_PUBLIC_URL="https://example.org",
                            EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
        ctx.enable()
        self.addCleanup(ctx.disable)
        self.owner, self.reader, self.junior = [
            Subject.objects.create(user=User.objects.create_user(username=name, email=f"{name}@example.org"),
                                   gender="M", first_name=name, last_name="К.")
            for name in ("owner", "reader", "junior")]
        self.archive = create_archive(title="Вместе", description="", created_by=self.owner)
        self.a = self.archive.pk
        self.jr = Membership.objects.create(subject=self.junior, archive=self.archive, role="junior")
        self.client.force_login(self.owner.user)

    def enroll(self):
        m = Membership.objects.create(subject=self.reader, archive=self.archive, role="observer")
        self.client.force_login(self.reader.user)
        return m

    def send(self, route, *args, **data):
        result = self.client.post(reverse(route, args=args), data)
        self.assertEqual(result.status_code, 302, (result.context["form"].errors
                         if result.status_code == 200 and result.context else str(result.status_code)))
        return result

    def invite(self, **params):
        self.send("invitations", self.a, method="email", role="observer", days=3,
                  email=params.pop("email", self.reader.user.email), **params)
        return urlsplit(mail.outbox[-1].body.splitlines()[-1]).path

    def test_invite(self):
        path = self.invite()
        self.assertNotIn(path.split("/")[-2], Invitation.objects.get().token_hash)
        self.client.logout()
        self.assertContains(self.client.get(path, follow=True), "Войдите")
        self.client.force_login(self.junior.user)
        self.assertEqual(self.client.get(path, follow=True).status_code, 403)
        self.client.force_login(self.reader.user)
        self.assertContains(self.client.get(path, follow=True), "Принять приглашение")
        self.send("accept_invite", invitation=Invitation.objects.latest("pk").pk, action="accept")
        self.assertEqual(Invitation.objects.get().status, "accepted")
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(Membership.objects.get(subject=self.reader).role, "observer")

    def test_friend_lifecycle(self):
        from .models import Friendship
        path = reverse("friends")
        self.assertContains(self.client.get("/"), "Поиск по личному номеру")
        self.assertContains(self.client.get(path, {"number": self.reader.personal_number}), "Добавить в друзья")
        self.send("friends", action="add", number=self.reader.personal_number)
        relation = Friendship.objects.get()
        profile = reverse("friend_profile", args=[relation.pk])
        self.assertEqual(self.client.get(profile).status_code, 404)
        decision = reverse("friend_decide", args=[relation.pk])
        self.assertEqual(self.client.post(decision, {"action": "accept"}).status_code, 404)
        self.client.force_login(self.reader.user)
        self.send("friends", action="add", number=self.owner.personal_number)
        self.assertEqual(Friendship.objects.count(), 1)
        self.assertContains(self.client.get(reverse("notifications"), {"preview": 1}), decision)
        self.assertEqual(self.client.get(reverse("notification_count")).json()["unread"], 1)
        self.send("friend_decide", relation.pk, action="accept")
        self.assertContains(self.client.get(path), profile)
        self.assertNotContains(self.client.get(profile), self.owner.user.email)
        self.client.force_login(self.owner.user)
        self.assertContains(self.client.get(profile), self.reader.personal_number)
        self.send("friends", action="remove", id=relation.pk)
        self.assertEqual(self.client.get(profile).status_code, 404)
        self.assertFalse(Friendship.objects.exists())

    def test_link_history(self):
        url = reverse("invitations", args=[self.a])
        data = dict(method="link", role="junior", days=14)
        self.assertNotContains(self.client.get(url), 'name="email"')
        for change in (dict(days=4), dict(role="senior"), dict(bind_guest="on")):
            self.client.post(url, {**data, **change})
        self.assertFalse(Invitation.objects.exists())
        self.invite()
        other = create_archive(title="Другой", description="", created_by=self.owner)
        self.client.post(reverse("invitations", args=[other.pk]), data)
        result = self.client.post(url, data)
        link = result.context["link"]
        self.assertContains(result, link)
        history = self.client.get(url, {"tab": "history"})
        self.assertContains(history, "Приглашение № 2")
        self.assertNotContains(history, "Приглашение № 3")
        self.assertNotContains(history, link)
        self.client.force_login(self.reader.user)
        path = urlsplit(link).path
        self.client.get(path, follow=True)
        self.send("accept_invite", invitation=Invitation.objects.latest("pk").pk, action="accept")
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(Membership.objects.get(subject=self.reader).role, "junior")

    def test_log_and_members(self):
        self.enroll()
        self.client.force_login(self.owner.user)
        self.send("member_change", self.a, self.jr.pk, action="suspended")
        page = self.client.get(reverse("members", args=[self.a]))
        self.assertContains(page, "Вернуть доступ")
        self.assertNotContains(page, "Постоянные разрешения")
        AuditLog.objects.update(created_at=timezone.now() - timedelta(days=8))
        self.send("member_change", self.a, self.jr.pk, action="active")
        page = self.client.get(reverse("requests", args=[self.a]))
        self.assertEqual(len(page.context["events"]), 1)

    def test_smtp_setup(self):
        from pathlib import Path
        from unittest.mock import patch
        from dotenv import dotenv_values
        from django.core.management.base import CommandError
        from smtplib import SMTPAuthenticationError
        with tempfile.TemporaryDirectory() as folder, self.settings(
            BASE_DIR=Path(folder) / "src", ALLOWED_HOSTS=["localhost"]
        ), patch("archive.management.commands.setup_smtp.EmailBackend") as backend, patch(
            "archive.management.commands.setup_smtp.getpass", return_value="example-only"
        ):
            env = Path(folder) / ".env"
            env.write_text("OTHER=keep\n", encoding="utf-8")
            values = ["one@example.org", "smtp.example.org", "465", "", ""]
            backend.return_value.__enter__.side_effect = SMTPAuthenticationError(535, b"failed")
            with patch("builtins.input", side_effect=values), self.assertRaises(CommandError):
                call_command("setup_smtp")
            self.assertEqual(dict(dotenv_values(env)), {"OTHER": "keep"})
            backend.return_value.__enter__.side_effect = None
            with patch("builtins.input", side_effect=values):
                call_command("setup_smtp")
            backend.return_value.send_messages.assert_not_called()
            self.assertEqual(dotenv_values(env)["EMAIL_USE_SSL"], "True")
            self.assertEqual(dotenv_values(env)["OTHER"], "keep")
            values[2] = "587"
            with patch("builtins.input", side_effect=values):
                call_command("setup_smtp", test=True)
            backend.return_value.send_messages.assert_called_once()
            self.assertEqual(dotenv_values(env)["EMAIL_USE_TLS"], "True")

    def test_number_only(self):
        data = dict(role="observer", days=3, personal_number=self.reader.personal_number.lower())
        for method in ["number", "email", "link"]:
            self.client.post(reverse("invitations", args=[self.a]), dict(data, method=method, email="a@example.org"))
        self.assertFalse(Invitation.objects.exists())
        self.send("invitations", self.a, method="number", **data)
        invitation = Invitation.objects.get()
        self.assertEqual(invitation.recipient, self.reader)
        self.assertFalse(mail.outbox)
        path = reverse("personal_invite", args=[invitation.pk])
        self.assertEqual(self.client.get(path).status_code, 404)
        self.client.force_login(self.reader.user)
        self.assertContains(self.client.get(reverse("notifications")), path)
        self.assertEqual(self.client.get(reverse("notification_count")).json()["unread"], 1)
        self.send("personal_invite", invitation.pk, invitation=invitation.pk, action="accept")
        self.assertEqual(self.client.get(reverse("notification_count")).json()["unread"], 0)

    def test_observer_invites_by_number_after_approval(self):
        self.enroll()
        target = Subject.objects.create(user=User.objects.create_user(username="target"),
                                        gender="W", first_name="А", last_name="К")
        self.send("propose", self.a, "invite", method="number", personal_number=target.personal_number)
        self.assertFalse(Invitation.objects.exists())
        req = ApprovalRequest.objects.get()
        self.client.force_login(self.owner.user)
        self.send("decide", self.a, req.pk, action="approve")
        item = Invitation.objects.get(recipient=target)
        self.client.force_login(target.user)
        self.send("personal_invite", item.pk, invitation=item.pk, action="decline")
        self.assertFalse(Membership.objects.filter(subject=target).exists())
        self.assertEqual(self.client.get(reverse("personal_invite", args=[item.pk])).status_code, 404)
        self.assertFalse(mail.outbox)

    def test_expired_cancel_decline(self):
        path = self.invite()
        self.send("cancel_invite", self.a, Invitation.objects.get().pk)
        self.assertEqual(self.client.get(path).status_code, 404)
        path = self.invite()
        Invitation.objects.update(expires_at=timezone.now() - timedelta(days=1))
        self.assertEqual(self.client.get(path).status_code, 404)
        path = self.invite()
        self.client.force_login(self.reader.user)
        self.client.get(path)
        self.send("accept_invite", invitation=Invitation.objects.latest("pk").pk, action="decline")
        self.assertFalse(Membership.objects.filter(subject=self.reader).exists())
        self.assertEqual(Invitation.objects.latest("pk").status, "declined")

    def test_email(self):
        self.send("invitations", self.a, method="email", role="junior", days=2, email=self.reader.user.email)
        self.assertEqual(len(mail.outbox), 1)
        path = urlsplit(mail.outbox[0].body.splitlines()[-1]).path
        self.client.force_login(self.reader.user)
        self.client.get(path)
        self.send("accept_invite", invitation=Invitation.objects.latest("pk").pk, action="accept")
        self.assertEqual(Membership.objects.get(subject=self.reader).role, "junior")

    def test_approval(self):
        member = self.enroll()
        self.send("propose", self.a, "draft", title="Событие", description="Текст", danger="beta",
                  participants=[self.reader.pk], photo=photo("cover.png"), attachment=photo(), kind="image")
        req = ApprovalRequest.objects.get()
        self.assertFalse(Object.objects.exists())
        self.assertEqual(req.attachments.count(), 2)
        self.assertEqual(self.client.post(reverse("decide", args=[self.a, req.pk]),
                                         {"action": "approve"}).status_code, 403)
        self.client.force_login(self.junior.user)
        self.assertContains(self.client.get(reverse("requests", args=[self.a])), "Событие")
        temp = [a.temporary for a in req.attachments.all()]
        with self.captureOnCommitCallbacks(execute=True):
            self.send("decide", self.a, req.pk, action="approve")
        self.assertTrue(all(not f.storage.exists(f.name) for f in temp))
        obj = Object.objects.get()
        self.assertTrue(obj.photo)
        self.assertEqual(obj.author, self.reader)
        self.assertEqual(obj.danger, "beta")
        self.assertEqual(obj.artifacts.get().media, obj.media_files.get())
        self.assertFalse(req.attachments.exists())
        self.assertFalse(member.grants.exists())
        self.assertEqual(self.client.post(reverse("decide", args=[self.a, req.pk]),
                                         {"action": "approve"}).status_code, 404)
        self.client.force_login(self.reader.user)
        self.assertContains(self.client.get(reverse("workspace", args=[obj.pk])), "Шаг 2")
        self.assertEqual(self.client.post(reverse("workspace", args=[obj.pk])).status_code, 403)
        self.assertEqual(self.client.post(reverse("object_new", args=[self.a])).status_code, 403)

    def test_permanent(self):
        member = self.enroll()
        self.send("propose", self.a, "guest", first_name="А", last_name="Б", gender="W")
        req = ApprovalRequest.objects.get()
        self.client.force_login(self.junior.user)
        self.assertEqual(self.client.post(reverse("decide", args=[self.a, req.pk]),
                                         {"action": "always"}).status_code, 403)
        self.client.force_login(self.owner.user)
        self.assertContains(self.client.get(reverse("permissions", args=[self.a])), "Делегировать")
        self.send("permissions", self.a, action="delegate", member=self.jr.pk, enable="1")
        self.client.force_login(self.junior.user)
        self.send("decide", self.a, req.pk, action="always")
        self.assertTrue(StandingPermission.objects.filter(membership=member, action="guest").exists())
        self.client.force_login(self.reader.user)
        self.send("propose", self.a, "guest", first_name="В", last_name="Г", gender="W")
        self.assertEqual(Subject.objects.filter(user=None).count(), 2)
        self.assertEqual(ApprovalRequest.objects.count(), 1)
        self.client.force_login(self.junior.user)
        self.send("permissions", self.a, member=member.pk, action="guest", enable="0")
        self.assertFalse(member.grants.filter(revoked_at=None).exists())

    def test_retention(self):
        self.enroll()
        self.send("propose", self.a, "draft", title="Запрос", description="Пример", attachment=photo(), kind="image")
        req = ApprovalRequest.objects.get()
        file = req.attachments.get().temporary
        self.client.force_login(self.owner.user)
        self.send("decide", self.a, req.pk, action="reject", comment="Нет")
        self.assertTrue(file.storage.exists(file.name))
        ApprovalRequest.objects.update(decided_at=timezone.now() - timedelta(days=31))
        with self.captureOnCommitCallbacks(execute=True):
            call_command("purge_requests")
        self.assertFalse(ApprovalRequest.objects.exists())
        self.assertFalse(file.storage.exists(file.name))
        self.assertEqual(AuditLog.objects.filter(entity="approvalrequest").count(), 2)

    def test_edit_snapshot(self):
        self.enroll()
        obj = Object.objects.create(archive=self.archive, author=self.owner, title="До", description="Текст",
                                    open_proposals=True)
        media = Media.objects.create(object=obj, media_type="image", file=photo())
        for title in ("После", "Устаревший"):
            self.send("propose_edit", self.a, "edit", obj.pk, title=title, description="Текст", existing=[media.pk])
        first, second = ApprovalRequest.objects.order_by("pk")
        self.client.force_login(self.owner.user)
        self.send("decide", self.a, first.pk, action="approve")
        self.send("decide", self.a, second.pk, action="approve")
        obj.refresh_from_db()
        self.assertEqual(obj.title, "После")
        self.assertEqual(Artifact.objects.get().media, media)
        self.assertEqual(Media.objects.count(), 1)
        second.refresh_from_db()
        self.assertEqual(second.status, "pending")

    def test_dossier(self):
        self.enroll()
        self.client.force_login(self.owner.user)
        self.send("object_new", self.a, title="Лето", description="Город", photo=photo(),
                  participants=[self.owner.pk, self.reader.pk])
        obj = Object.objects.get()
        self.assertContains(self.client.get("/archive/"), "✏️ Черновик")
        Transcript.objects.create(archive=self.archive, name="Диалог", content="Текст").related_objects.add(obj)
        Visualization.objects.create(object=obj, text="Фото")
        self.send("workspace", obj.pk, danger="gamma")
        self.assertContains(self.client.get("/archive/"), "risk-gamma")
        self.assertContains(self.client.get(reverse("workspace", args=[obj.pk])), "Отмена")
        self.assertContains(self.client.get(reverse("detail", args=[obj.pk])), "person-link", count=3)
        Subject.objects.filter(pk=self.reader.pk).update(hobbies="Личная запись", phone="9876543210",
                                                      birth_date="2001-08-16", email="hidden@example.org")
        profile = self.client.get(reverse("person", args=[obj.pk, self.reader.pk]))
        self.assertContains(profile, "reader")
        for value in ["Личная запись", "9876543210", "16.08.2001", "hidden@example.org", "Изменить профиль"]:
            self.assertNotContains(profile, value)
        self.assertNotContains(profile, self.reader.user.email)
        self.assertEqual(self.client.get(reverse("person", args=[obj.pk, self.junior.pk])).status_code, 404)

    def test_guest_binding(self):
        guest = Subject.objects.create(first_name="Гость", last_name="К.", gender="W")
        Membership.objects.create(subject=guest, archive=self.archive)
        obj = Object.objects.create(archive=self.archive, author=self.owner, title="Парк", description="Лето")
        obj.participants.add(guest, self.owner)
        self.reader.user.set_password("Test-9002-VV")
        self.reader.user.save()
        path = self.invite(guest=guest.pk)
        self.client.force_login(self.reader.user)
        self.assertContains(self.client.get(path, follow=True), "Подтверждаю")
        iid = Invitation.objects.get().pk
        self.send("accept_invite", invitation=iid, action="accept", confirm_guest="on", password="wrong")
        self.assertFalse(Membership.objects.filter(subject=self.reader).exists())
        self.send("accept_invite", invitation=iid, action="accept", confirm_guest="on", password="Test-9002-VV")
        self.assertTrue(obj.participants.filter(pk=self.reader.pk).exists())
        self.assertFalse(obj.participants.filter(pk=guest.pk).exists())

    def test_register_from_link(self):
        path = self.invite(email="new@example.org")
        self.client.logout()
        self.client.get(path, follow=True)
        page = self.client.post("/register/", dict(username="newaccount", first_name="А", last_name="Б",
                                gender="W", email="new@example.org", password1="RLL-test-372abc",
                                password2="RLL-test-372abc"), follow=True)
        self.assertContains(page, "Принять приглашение")
        self.assertFalse(Membership.objects.filter(archive=self.archive, subject__user__username="newaccount").exists())
        self.send("accept_invite", invitation=Invitation.objects.get().pk, action="accept")
        self.assertTrue(Membership.objects.filter(archive=self.archive, subject__user__username="newaccount").exists())

    def test_scope_and_withdraw(self):
        member = self.enroll()
        self.send("propose", self.a, "draft", title="Тест", description="Текст")
        req = ApprovalRequest.objects.get()
        self.send("decide", self.a, req.pk, action="withdraw")
        self.client.force_login(self.owner.user)
        self.assertEqual(self.client.post(reverse("decide", args=[self.a, req.pk]),
                                         {"action": "approve"}).status_code, 404)
        self.send("permissions", self.a, member=member.pk, action="draft", enable="1")
        other = create_archive(title="Второй", description="", created_by=self.owner)
        Membership.objects.create(archive=other, subject=self.reader)
        self.client.force_login(self.reader.user)
        self.send("object_new", self.a, title="Тест", description="Итог")
        self.assertEqual(self.client.post(reverse("object_new", args=[other.pk]),
                                         {"title": "Скрытый", "description": "Нет"}).status_code, 403)
        self.assertEqual(Object.objects.count(), 1)
        self.assertEqual(self.client.get(reverse("permissions", args=[self.a])).status_code, 403)
