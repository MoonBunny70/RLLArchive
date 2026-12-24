import tempfile
from io import BytesIO

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from accounts.models import Subject
from archive.models import Archive, Artifact, Media, Membership, Object, Transcript, Visualization
from archive.services import create_archive


def photo(name="avatar.png"):
    out = BytesIO()
    Image.new("RGB", (20, 20), "navy").save(out, "PNG")
    return SimpleUploadedFile(name, out.getvalue(), "image/png")


class WebEditorTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        context = self.settings(MEDIA_ROOT=folder.name)
        context.enable()
        self.addCleanup(context.disable)
        self.user = User.objects.create_user(username="me")
        self.author = Subject.objects.create(user=self.user, first_name="А", last_name="Б", gender="M")
        self.friend = Subject.objects.create(user=User.objects.create_user(username="friend"),
                                             first_name="В", last_name="Г", gender="W")
        self.archive = create_archive(title="Вместе", description="", created_by=self.author)
        self.client.force_login(self.user)

    def send(self, route, *args, **data):
        url = reverse(route, args=args)
        result = self.client.post(url, data)
        self.assertEqual(result.status_code, 302, (url, result.content.decode()[-1500:]))
        return result

    def draft(self):
        self.send("object_new", self.archive.pk, title="Первые шаги", description="Возле дома",
                  participants=[self.author.pk])
        return Object.objects.get(archive=self.archive)

    def test_profile(self):
        self.assertNotContains(self.client.get("/profile/edit/"), "errorlist")
        values = dict(first_name="Иван", last_name="К.", profile_status="я" * 200)
        with self.captureOnCommitCallbacks(execute=True):
            self.send("profile_edit", **values, avatar=photo(), status="archived", user=self.friend.user_id)
        self.author.refresh_from_db()
        self.assertEqual(self.author.status, "active")
        self.assertEqual(self.author.user, self.user)
        self.assertContains(self.client.get("/profile/"), "я" * 200)
        old = self.author.avatar
        with self.captureOnCommitCallbacks(execute=True):
            self.send("profile_edit", **values, avatar=photo("new.png"))
        self.assertFalse(old.storage.exists(old.name))
        response = self.client.get("/profile/avatar/")
        self.assertTrue(b"".join(response.streaming_content))
        values["profile_status"] += "x"
        self.assertContains(self.client.post("/profile/edit/", values), "errorlist")
        values["profile_status"] = ""
        with self.captureOnCommitCallbacks(execute=True):
            self.send("profile_edit", **values, remove_avatar="on")
        self.assertEqual(self.client.get("/profile/avatar/").status_code, 404)

    def test_web_dossier(self):
        a = self.archive.pk
        self.assertContains(self.client.get(reverse("members", args=[a])), "без аккаунта")
        self.send("members", a, mode="guest", first_name="Иван", last_name="К.", gender="M")
        guest = Subject.objects.get(user=None)
        self.assertContains(self.client.get(reverse("object_new", args=[a])), guest.personal_number)
        obj = self.draft()
        p = obj.pk
        self.assertContains(self.client.get("/archive/"), "Первые шаги")
        self.assertContains(self.client.get(reverse("workspace", args=[p])), "Шаг 2 из 2")
        self.send("workspace", p)
        obj.refresh_from_db()
        self.assertEqual(obj.status, "draft")
        self.send("object_edit", p, title="Ночь", description="Город", participants=[self.author.pk, guest.pk])
        for kind in ("media", "artifact", "transcript", "visual"):
            self.assertNotContains(self.client.get(reverse("part_new", args=[p, kind])), "errorlist")
        self.send("part_new", p, "media", media_type="image", file=photo())
        media = Media.objects.get()
        self.send("part_edit", p, "media", media.pk, file=photo("edited.png"))
        self.send("part_new", p, "artifact", artifact_type="image", description="Снимок", media=media.pk)
        self.send("part_new", p, "visual", text="Город ночью", media=[media.pk])
        self.send("part_new", p, "transcript", name="Начало", content="Привет")
        self.send("workspace", p)
        self.assertContains(self.client.get(reverse("detail", args=[p])), "RLL-001-F1")
        self.send("part_delete", p, "media", media.pk)
        self.assertTrue(Media.objects.exists())
        self.send("part_edit", p, "visual", Visualization.objects.get().pk, text="Пустая улица")
        self.send("part_edit", p, "artifact", Artifact.objects.get().pk,
                  artifact_type="image", description="Новое описание")
        self.send("part_delete", p, "artifact", Artifact.objects.get().pk)
        self.send("part_delete", p, "media", media.pk)
        self.assertFalse(Media.objects.exists())
        self.send("part_delete", p, "transcript", Transcript.objects.get().pk)
        self.assertTrue(Transcript.objects.exists())
        self.send("part_delete", p, "visual", Visualization.objects.get().pk)
        self.assertTrue(Visualization.objects.exists())
        self.send("object_delete", p)
        self.assertEqual(self.client.get(reverse("detail", args=[p])).status_code, 404)

    def test_permissions(self):
        obj = self.draft()
        a = self.archive.pk
        Membership.objects.create(archive=self.archive, subject=self.friend, role="observer")
        member = Membership.objects.get(subject=self.friend)
        self.client.force_login(self.friend.user)
        self.assertNotContains(self.client.get("/archive/"), "Первые шаги")
        self.assertNotContains(self.client.get("/archive/"), "Новый объект")
        for route in ["object_new", "archive_delete", "archive_edit", "members"]:
            self.assertEqual(self.client.post(reverse(route, args=[a])).status_code, 403)
        self.client.force_login(self.user)
        self.send("member_change", a, member.pk, action="junior")
        self.client.force_login(self.friend.user)
        self.assertContains(self.client.get("/archive/"), "Новый объект")
        self.send("object_new", a, title="Другое", description="Текст", author=self.author.pk)
        self.assertEqual(Object.objects.get(title="Другое").author, self.friend)
        self.assertEqual(self.client.get(reverse("workspace", args=[obj.pk])).status_code, 200)
        self.assertEqual(self.client.post(reverse("object_delete", args=[obj.pk])).status_code, 404)
        obj.status = "registered"
        obj.save()
        for route in ("workspace", "object_edit", "object_delete"):
            self.assertEqual(self.client.post(reverse(route, args=[obj.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse("part_new", args=[obj.pk, "media"])).status_code, 404)
        member.status = "suspended"
        member.save()
        self.assertEqual(self.client.post(reverse("object_new", args=[a])).status_code, 404)

    def test_archive_changes(self):
        self.send("archive_new", title="Отпуск")
        a = Archive.objects.get(title="Отпуск")
        self.assertEqual(a.created_by, self.author)
        self.send("archive_edit", a.pk, title="Море", description="Лето")
        self.assertContains(self.client.get("/archive/"), "Море")
        self.assertContains(self.client.get(reverse("archive_delete", args=[a.pk])), "Подтверждение")
        self.send("archive_delete", a.pk)
        self.assertNotContains(self.client.get("/archive/"), "Море")

    def test_close_account(self):
        self.user.set_password("Test-password-785")
        self.user.save()
        self.client.force_login(self.user)
        self.assertContains(self.client.post("/profile/delete/", {"password": "no"}), "Неверный пароль")
        self.send("profile_delete", password="Test-password-785")
        self.user.refresh_from_db()
        self.assertFalse(self.user.is_active)
        self.assertEqual(self.client.get("/archive/").status_code, 302)

    def test_shared_transcript(self):
        obj = self.draft()
        another = Object.objects.create(archive=self.archive, author=self.friend, title="Два", description="...")
        t = Transcript.objects.create(archive=self.archive, name="Общая", content="Старый текст")
        t.related_objects.add(obj, another)
        self.send("part_edit", obj.pk, "transcript", t.pk, name="Моя", content="Новый текст")
        self.assertEqual(another.transcripts.get().content, "Старый текст")
        self.assertEqual(obj.transcripts.get().content, "Новый текст")
        self.assertEqual(self.client.post(reverse("part_delete", args=[obj.pk, "transcript", t.pk])).status_code, 404)
