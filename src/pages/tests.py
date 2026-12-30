import tempfile

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import ProtectedError
from django.test import TestCase
from django.urls import reverse

from accounts.models import Subject
from archive.models import Archive, Artifact, Media, Membership, Object, Transcript, Visualization
from archive.services import create_archive, register_object


class ArchiveFlow(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.settings_context = self.settings(MEDIA_ROOT=folder.name)
        self.settings_context.enable()
        self.addCleanup(self.settings_context.disable)
        self.user = User.objects.create_user(username="one")
        self.owner = Subject.objects.create(user=self.user, gender="M", first_name="Дмитрий", last_name="К.")
        self.other = Subject.objects.create(gender="W", first_name="Анна", last_name="А.")
        self.archive = create_archive(title="Первый", description="", created_by=self.owner)
        self.draft = self.make_draft(self.archive)

    def make_draft(self, archive):
        return Object.objects.create(archive=archive, author=self.owner,
                                     title="Ночь у озера", description="У берега")

    def complete(self, obj):
        obj.participants.add(self.owner, self.other)
        t = Transcript.objects.create(name="Запись", content="Привет", archive=obj.archive)
        t.related_objects.add(obj)
        return Visualization.objects.create(object=obj, text="Пейзаж")

    def photo(self, obj):
        return Media.objects.create(object=obj, media_type="image",
                                    file=SimpleUploadedFile("lake.png", b"private"))

    def test_dossier_pages(self):
        self.client.force_login(self.user)
        obj = self.draft
        self.complete(obj)
        record = obj.transcripts.get()
        record.content = "я" * 1798 + "\r\n🌒!"
        record.save()
        Transcript.objects.create(archive=self.archive, name="Вторая", content="б" * 1800).related_objects.add(obj)
        register_object(obj.pk)
        path = reverse("detail", args=[obj.pk])
        first, start, end, last = [self.client.get(path, {"page": n}) for n in range(1, 5)]
        self.assertContains(first, 'rel="next" href="?page=2"')
        self.assertContains(first, "Лист 1 / 4")
        self.assertContains(start, "НАЧАЛО ЗАПИСИ")
        self.assertNotContains(start, "КОНЕЦ ЗАПИСИ")
        self.assertEqual(start.context["dialogue"], "я" * 1798 + "\n🌒")
        self.assertEqual(end.context["dialogue"], "!")
        self.assertContains(end, "КОНЕЦ ЗАПИСИ")
        self.assertContains(last, "б" * 1800)
        self.assertNotContains(last, 'rel="next"')
        self.assertEqual(first.context["signature"], last.context["signature"])
        for n in ["abc", 0, 5]:
            self.assertEqual(self.client.get(path, {"page": n}).status_code, 404)

    def test_visual_selection(self):
        from .editor_forms import ObjectForm, VisualizationForm
        obj = self.draft
        visual = self.complete(obj)
        other = self.make_draft(self.archive)
        self.complete(other)
        register_object(other.pk)
        obj.related_objects.add(other)
        artifact = Artifact.objects.create(object=obj, artifact_type="item", description="Билет")
        foreign = Artifact.objects.create(object=other, artifact_type="item", description="Чужой")
        data = dict(text="Кадр", artifacts=[artifact.pk], references=[other.pk])
        self.assertFalse(VisualizationForm(dict(data, artifacts=[foreign.pk]), instance=visual).is_valid())
        form = VisualizationForm(data, instance=visual)
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertEqual(ObjectForm(instance=obj).fields["title"].max_length, 40)
        register_object(obj.pk)
        self.client.force_login(self.user)
        response = self.client.get(reverse("detail", args=[obj.pk]))
        self.assertContains(response, "Детализация визуальных данных (RLL-002-1, RLL-001)")

    def test_playback(self):
        self.client.force_login(self.user)
        media = Media.objects.create(object=self.draft, media_type="audio",
                                     file=SimpleUploadedFile("voice.mp3", b"private"))
        path = reverse("media", args=[media.pk]) + "?play=1"
        response = self.client.get(path, HTTP_RANGE="bytes=1-3")
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response["Content-Range"], "bytes 1-3/7")
        self.assertEqual(b"".join(response.streaming_content), b"riv")
        self.assertEqual(self.client.get(path, HTTP_RANGE="bytes=7-").status_code, 416)
        Membership.objects.filter(subject=self.owner).update(status="suspended")
        self.assertEqual(self.client.get(path).status_code, 404)

    def test_large_playback(self):
        self.client.force_login(self.user)
        data = bytes(range(256)) * 823
        for kind, filename, mime in (("audio", "song.mp3", "audio/mpeg"), ("video", "clip.mp4", "video/mp4")):
            item = Media.objects.create(object=self.draft, media_type=kind,
                                        file=SimpleUploadedFile(filename, data))
            path = reverse("media", args=[item.pk]) + "?play=1"
            for header, expected in [("", data), ("bytes=512-150000", data[512:150001]),
                                     ("bytes=65535-", data[65535:]), ("bytes=-80000", data[-80000:])]:
                response = self.client.get(path, HTTP_RANGE=header)
                self.assertEqual(response.status_code, 206 if header else 200)
                self.assertEqual(response["Content-Type"], mime)
                self.assertEqual(int(response["Content-Length"]), len(expected))
                self.assertEqual(b"".join(response.streaming_content), expected)

    def test_guest(self):
        page = self.client.get("/")
        self.assertContains(page, "RLL-LOGO-1.png")
        self.assertNotContains(page, 'href="/archive/')
        for path in ("/profile/", "/archive/", "/archive/1/", "/files/1/", "/profile/avatar/"):
            self.assertRedirects(self.client.get(path), "/login/?next=" + path)

    def test_signup(self):
        form = dict(username="new", first_name="Оля", last_name="К.", gender="W",
                    email="o@example.org", password1="Lemon!9716River", password2="Lemon!9716River")
        self.assertContains(self.client.get("/register/"), "password2")
        response = self.client.post("/register/", form, follow=True)
        self.assertContains(response, "W-002")
        person = Subject.objects.get(user__username="new")
        membership = Membership.objects.get(subject=person)
        self.assertEqual(membership.role, "senior")
        self.assertEqual(membership.archive.counter.last_number, 0)
        self.assertContains(self.client.get("/archive/"), "пока нет")
        self.client.post("/logout/")
        self.assertEqual(self.client.get("/archive/").status_code, 302)
        self.assertRedirects(self.client.post("/login/", dict(username="new", password=form["password1"])),
                             "/profile/")
        self.client.post("/logout/")
        self.assertContains(self.client.post("/register/", form), "errorlist")
        self.assertEqual(User.objects.count(), 2)

    def test_register_incomplete(self):
        with self.assertRaises(ValueError):
            register_object(self.draft.pk)
        self.draft.participants.add(self.owner, self.other)
        with self.assertRaises(ValueError):
            register_object(self.draft.pk)
        Transcript.objects.create(archive=self.archive, name="Тест", content="Данные").related_objects.add(self.draft)
        with self.assertRaises(ValueError):
            register_object(self.draft.pk)
        self.archive.counter.refresh_from_db()
        self.assertEqual(self.archive.counter.last_number, 0)

    def test_sequences_and_permissions(self):
        self.client.force_login(self.user)
        path = reverse("detail", args=[self.draft.pk])
        self.assertEqual(self.client.get(path).status_code, 404)
        for obj in [self.draft, self.make_draft(create_archive(
                title="Другой", description="", created_by=self.other))]:
            visual = self.complete(obj)
            photo = self.photo(obj)
            artifact = Artifact.objects.create(object=obj, media=photo, artifact_type="image",
                                               description="Фото")
            visual.media.add(photo)
            item = register_object(obj.pk)
            self.assertEqual(item.personal_number, "RLL-001")
            artifact.refresh_from_db()
            photo.refresh_from_db()
            self.assertEqual(artifact.personal_number, "RLL-001-F1")
            self.assertEqual(photo.personal_number, artifact.personal_number)
            allowed = obj.pk == self.draft.pk
            status = 200 if allowed else 404
            self.assertEqual(self.client.get(reverse("detail", args=[obj.pk])).status_code, status)
            response = self.client.get(reverse("media", args=[photo.pk]))
            self.assertEqual(response.status_code, status)
            if allowed:
                self.assertEqual(b"".join(response.streaming_content), b"private")
            with self.assertRaises(ValueError):
                register_object(obj.pk)
        self.assertContains(self.client.get("/archive/"), "Ночь у озера", count=1)
        self.assertNotContains(self.client.get(path), "Привет")
        self.assertContains(self.client.get(path, {"page": 2}), "Привет")
        Membership.objects.filter(subject=self.owner).update(status="suspended")
        self.assertEqual(self.client.get(path).status_code, 404)
        self.assertEqual(self.client.get("/files/1/").status_code, 404)

    def test_admin(self):
        self.user.is_superuser = self.user.is_staff = True
        self.user.save()
        self.client.force_login(self.user)
        response = self.client.post("/admin/archive/archive/add/", {
            "title": "Из админки", "created_by": self.owner.pk, "status": "active", "_save": "1"})
        self.assertEqual(response.status_code, 302)
        archive = Archive.objects.get(title="Из админки")
        self.assertEqual(archive.counter.last_number, 0)
        self.assertTrue(Membership.objects.filter(archive=archive, role="senior").exists())
        self.assertContains(self.client.get("/admin/archive/object/add/"), 'name="archive"')
        for model in ("media", "artifact", "transcript", "visualization"):
            self.assertEqual(self.client.get(f"/admin/archive/{model}/add/").status_code, 200)

    def test_subject_cannot_be_deleted(self):
        with self.assertRaises(ProtectedError):
            self.other.delete()

    def test_admin_registration(self):
        self.user.is_superuser = self.user.is_staff = True
        self.user.save()
        self.client.force_login(self.user)
        response = self.client.post("/admin/archive/object/add/", {
            "title": "Событие", "danger": "beta", "description": "Описание", "archive": self.archive.pk,
            "author": self.owner.pk, "participants": [self.owner.pk, self.other.pk], "_save": "1"})
        self.assertEqual(response.status_code, 302)
        obj = Object.objects.get(title="Событие")
        self.complete(obj)
        self.client.post("/admin/archive/object/", {
            "_selected_action": [obj.pk], "action": "register_selected_objects", "index": "0"})
        obj.refresh_from_db()
        self.assertEqual(obj.personal_number, "RLL-001")

    def test_guards(self):
        from django.core.exceptions import ValidationError
        from django.db import transaction
        obj = self.draft
        visual = self.complete(obj)
        photo = self.photo(obj)
        with self.assertRaises(ValidationError), transaction.atomic():
            visual.media.add(photo)
        artifact = Artifact.objects.create(object=obj, media=photo, artifact_type="image", description="Фото")
        visual.media.add(photo)
        obj = register_object(obj.pk)
        for record in [visual, artifact, photo, obj.transcripts.first()]:
            with self.assertRaises(ProtectedError), transaction.atomic():
                record.delete()
        with self.assertRaises(ValidationError), transaction.atomic():
            obj.participants.remove(self.other)
        another = self.make_draft(create_archive(title="Второй", description="", created_by=self.other))
        with self.assertRaises(ValidationError), transaction.atomic():
            obj.related_objects.add(another)
        with self.assertRaises(ValidationError), transaction.atomic():
            obj.transcripts.first().related_objects.add(another)

    def test_counters_independent(self):
        obj = self.draft
        files = [self.photo(obj),
                 Media.objects.create(object=obj, media_type="audio",
                                      file=SimpleUploadedFile("voice.mp3", b"private")),
                 self.photo(obj)]
        self.assertEqual([x.personal_number for x in files], ["DRAFT-F1", "DRAFT-A1", "DRAFT-F2"])
        self.assertEqual(Artifact.objects.create(object=obj, artifact_type="item",
                                               description="Билет").personal_number, "DRAFT-1")
