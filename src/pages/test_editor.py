import tempfile
from datetime import date
from unittest.mock import patch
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

    def test_media_editor_players(self):
        obj = self.draft()
        for kind, filename in (("audio", "sound.mp3"), ("video", "clip.mp4")):
            data = b"sample" * 25000
            self.send("part_new", obj.pk, "media", media_type=kind, file=SimpleUploadedFile(filename, data))
            item = obj.media_files.get(media_type=kind)
            path = reverse("media", args=[item.pk]) + "?play=1"
            page = self.client.get(reverse("workspace", args=[obj.pk]))
            self.assertContains(page, f"<{kind} controls")
            self.assertContains(page, path)
            self.assertEqual(b"".join(self.client.get(path).streaming_content), data)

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

    def test_archive_quota_and_length(self):
        other = create_archive(title="Приглашение", description="", created_by=self.friend)
        Membership.objects.create(archive=other, subject=self.author)
        url = reverse("archive_new")
        response = self.client.post(url, {"title": "Длинное", "description": "я" * 351})
        self.assertIn("description", response.context["form"].errors)
        for n in range(9):
            self.send("archive_new", title=f"Фонд {n}", description="я" * 350)
        page = self.client.get(reverse("archive"))
        self.assertContains(page, 'class="collection"', count=1)
        self.assertEqual(page.context["fund"].paginator.num_pages, 11)
        self.assertContains(self.client.get("/archive/?fund=2"), "Приглашение")
        self.assertNotContains(page, f'href="{url}"')
        self.assertContains(self.client.post(url, {"title": "Ещё"}), "не более 10")
        self.send("archive_edit", self.archive.pk, title="Переименован")
        self.send("archive_delete", self.archive.pk)
        self.send("archive_new", title="Замена")
        self.assertEqual(self.author.created_archives.filter(status="active").count(), 10)

    def test_folder_excerpt_and_permissions(self):
        obj = self.draft()
        obj.description = "я" * 100 + "остаток"
        obj.save()
        page = self.client.get(reverse("archive"))
        self.assertContains(page, "я" * 100 + "...")
        self.assertNotContains(page, "остаток")
        self.assertLess(page.content.index(b'class="add-case"'), page.content.index(b'class="case-folder'))
        self.assertContains(page, reverse("archive_delete", args=[self.archive.pk]))
        Membership.objects.create(archive=self.archive, subject=self.friend)
        self.client.force_login(self.friend.user)
        page = self.client.get(reverse("archive"))
        self.assertNotContains(page, reverse("archive_delete", args=[self.archive.pk]))
        self.assertContains(page, reverse("propose", args=[self.archive.pk, "draft"]))

    def test_individual_visual_notes(self):
        obj = self.draft()
        obj.participants.add(self.friend)
        Transcript.objects.create(archive=self.archive, name="Диалог", content="Текст").related_objects.add(obj)
        media = Media.objects.create(object=obj, media_type="image", file=photo())
        image = Artifact.objects.create(object=obj, media=media, artifact_type="image", description="Фото")
        item = Artifact.objects.create(object=obj, artifact_type="item", description="Компас")
        path = reverse("part_new", args=[obj.pk, "visual"])
        self.assertContains(self.client.get(path), f'name="note_{image.pk}"')
        data = {"media": [media.pk], "artifacts": [item.pk], f"note_{image.pk}": "Свет на воде"}
        self.assertContains(self.client.post(path, data), "Заполните пояснение")
        data[f"note_{item.pk}"] = "Стрелка неподвижна"
        self.send("part_new", obj.pk, "visual", **data)
        self.send("workspace", obj.pk)
        page = self.client.get(reverse("detail", args=[obj.pk]))
        self.assertContains(page, "Свет на воде")
        self.assertContains(page, "Стрелка неподвижна")
        self.assertContains(page, reverse("media", args=[media.pk]), count=1)
        self.send("part_edit", obj.pk, "visual", obj.visualization.pk,
                  text="Общий текст", artifacts=[item.pk], **{f"note_{item.pk}": "Новая запись"})
        page = self.client.get(reverse("detail", args=[obj.pk]))
        self.assertContains(page, "Новая запись")
        self.assertNotContains(page, "Свет на воде")
        self.assertContains(page, "Медиаматериалы")

    def test_reuse_registered_number(self):
        from archive.services import register_object
        def register():
            obj = Object.objects.create(archive=self.archive, author=self.author, title="Запись", description="Текст")
            obj.participants.add(self.author, self.friend)
            Transcript.objects.create(archive=self.archive, name="Диалог", content="Текст").related_objects.add(obj)
            Visualization.objects.create(object=obj, text="Поляна")
            return register_object(obj.pk)

        first, middle, high = register(), register(), register()
        self.send("object_delete", middle.pk)
        self.assertEqual(register().personal_number, "RLL-002")
        high.refresh_from_db()
        self.assertEqual(high.personal_number, "RLL-003")
        Object.objects.filter(pk=first.pk).update(status="archived")
        self.assertEqual(register().personal_number, "RLL-001")
        last = register()
        self.assertEqual(last.personal_number, "RLL-004")
        self.send("object_delete", last.pk)
        self.archive.counter.refresh_from_db()
        self.assertEqual(self.archive.counter.last_number, 3)
        self.assertEqual(register().personal_number, "RLL-004")

    def test_reuse_first_free_number(self):
        obj = self.draft()
        def image():
            return Media.objects.create(object=obj, media_type="image", file=photo())

        first, middle, last = image(), image(), image()
        middle.delete()
        self.assertEqual(image().personal_number, "DRAFT-F2")
        last.refresh_from_db()
        self.assertEqual(last.personal_number, "DRAFT-F3")
        linked = Artifact.objects.create(object=obj, media=first, artifact_type="image", description="Фото")
        linked.delete()
        self.assertEqual(Artifact.objects.create(object=obj, media=first, artifact_type="image",
                                                 description="Фото").personal_number, "DRAFT-F1")
        item = Artifact.objects.create(object=obj, artifact_type="item", description="Первый")
        second = Artifact.objects.create(object=obj, artifact_type="item", description="Второй")
        item.delete()
        self.assertEqual(Artifact.objects.create(object=obj, artifact_type="item",
                                                 description="Замена").personal_number, "DRAFT-1")
        second.refresh_from_db()
        self.assertEqual(second.personal_number, "DRAFT-2")

    def test_restore_deleted_media_and_replaced_file(self):
        obj = self.draft()
        old = Media.objects.create(object=obj, media_type="image", file=photo())
        original = old.file.name
        page = self.client.get(reverse("workspace", args=[obj.pk]))
        self.assertContains(page, 'class="action undo"', count=4)
        with self.captureOnCommitCallbacks(execute=True):
            self.send("part_edit", obj.pk, "media", old.pk, file=photo("replacement.png"))
            self.send("part_delete", obj.pk, "media", old.pk)
        self.assertTrue(old.file.storage.exists(original))
        self.send("part_new", obj.pk, "media", media_type="image", file=photo("another.png"))
        added = obj.media_files.get()
        self.assertEqual(added.personal_number, old.personal_number)
        self.send("part_new", obj.pk, "artifact", artifact_type="item", description="Билет")
        url = reverse("part_reset", args=[obj.pk, "media"])
        self.assertContains(self.client.get(url), "момент открытия")
        self.assertEqual(obj.media_files.get().pk, added.pk)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(url)
        self.assertTrue(response.url.endswith("#media"))
        self.assertEqual(obj.media_files.get().file.name, original)
        self.assertTrue(old.file.storage.exists(original))
        self.assertFalse(added.file.storage.exists(added.file.name))
        self.assertEqual(obj.artifacts.get().description, "Билет")
        self.send("part_reset", obj.pk, "artifact")
        self.assertFalse(obj.artifacts.exists())

    def test_reset_registered_visual_and_shared_transcript(self):
        obj = self.draft()
        other = Object.objects.create(archive=self.archive, author=self.author, title="Другое", description="Текст")
        obj.participants.add(self.friend)
        t = Transcript.objects.create(archive=self.archive, name="Разговор", content="До")
        t.related_objects.add(obj, other)
        item = Artifact.objects.create(object=obj, artifact_type="item", description="Ключ", visual_note="Бронза")
        visual = Visualization.objects.create(object=obj, text="Металл")
        visual.artifacts.add(item)
        self.send("workspace", obj.pk)
        self.client.get(reverse("workspace", args=[obj.pk]))
        self.send("part_edit", obj.pk, "transcript", t.pk, name="Копия", content="После")
        self.send("part_edit", obj.pk, "visual", visual.pk, text="Правка", artifacts=[item.pk],
                  **{f"note_{item.pk}": "Сталь"})
        self.send("part_reset", obj.pk, "visual")
        item.refresh_from_db()
        visual.refresh_from_db()
        self.assertEqual(item.visual_note, "Бронза")
        self.assertEqual(visual.text, "Металл")
        self.assertEqual(obj.transcripts.get().content, "После")
        self.send("part_reset", obj.pk, "transcript")
        self.assertEqual(obj.transcripts.get(), t)
        self.assertEqual(other.transcripts.get(), t)
        self.assertEqual(Transcript.objects.count(), 1)

    def test_restore_artifact_and_new_visual(self):
        obj = self.draft()
        old = Artifact.objects.create(object=obj, artifact_type="item", description="До")
        self.client.get(reverse("workspace", args=[obj.pk]))
        self.send("part_delete", obj.pk, "artifact", old.pk)
        self.send("part_new", obj.pk, "artifact", artifact_type="item", description="После")
        new = obj.artifacts.get()
        self.send("part_new", obj.pk, "visual", text="Новое", artifacts=[new.pk])
        self.send("part_reset", obj.pk, "artifact")
        self.assertEqual(obj.artifacts.get(), new)
        self.send("part_reset", obj.pk, "visual")
        self.assertFalse(Visualization.objects.filter(object=obj).exists())
        self.send("part_reset", obj.pk, "artifact")
        self.assertEqual(obj.artifacts.get(), old)

    def test_expired_session_cleanup(self):
        from datetime import timedelta
        from django.utils import timezone
        from archive.models import EditSession
        from .undo import cleanup_expired

        obj = self.draft()
        old = Media.objects.create(object=obj, media_type="image", file=photo())
        state = self.client.get(reverse("workspace", args=[obj.pk])).context["state"]
        with self.captureOnCommitCallbacks(execute=True):
            self.send("part_delete", obj.pk, "media", old.pk)
        self.assertTrue(old.file.storage.exists(old.file.name))
        EditSession.objects.filter(pk=state.pk).update(expires=timezone.now() - timedelta(seconds=1))
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(cleanup_expired(), 1)
        self.assertFalse(old.file.storage.exists(old.file.name))

    def test_resume_editor_and_keep_undo(self):
        obj = self.draft()
        url = reverse("workspace", args=[obj.pk])
        state = self.client.get(url).context["state"]
        token = f"?edit={state.pk}"
        change = self.client.post(reverse("part_new", args=[obj.pk, "transcript"]) + token,
                                  {"name": "Запись", "content": "Текст"})
        self.assertEqual(change.url, url + token + "#transcript")
        page = self.client.get(change.url)
        self.assertEqual(page.context["state"].changed, ["transcript"])
        self.assertContains(page, reverse("part_reset", args=[obj.pk, "transcript"]) + token)
        fresh = self.client.get(url)
        self.assertFalse(fresh.context["state"].changed)
        self.client.post(reverse("part_reset", args=[obj.pk, "transcript"]) + token)
        self.assertTrue(obj.transcripts.exists())

    def test_reset_rejects_stale_session(self):
        obj = self.draft()
        self.client.get(reverse("workspace", args=[obj.pk]))
        self.send("part_new", obj.pk, "transcript", name="Запись", content="Оригинал")
        obj.save(update_fields=["updated_at"])
        self.send("part_reset", obj.pk, "transcript")
        self.assertTrue(obj.transcripts.exists())

    def test_identity_sheet(self):
        self.author.phone = "1234567890"
        self.author.save()
        self.assertNotContains(self.client.get("/profile/edit/"), 'name="phone"')
        self.assertContains(self.client.get("/profile/"), "<dt>Возраст</dt><dd>Засекречено</dd>")
        self.send("profile_edit", first_name="Иван", last_name="Орлов", patronymic="Петрович",
                  birth_date="2000-03-22", height="180", weight="74.5", phone="not saved",
                  marital_status="single", smoking_attitude="never", alcohol_attitude="never",
                  email="ivan@example.org", hometown="Москва", hobbies="Музыка")
        self.author.refresh_from_db()
        self.assertEqual(self.author.phone, "1234567890")
        with patch("pages.views.timezone.localdate", return_value=date(2026, 3, 21)):
            page = self.client.get("/profile/")
        for value in ["Орлов Иван Петрович", "ДОСЬЕ ЛИЧНОСТИ", "22.03.2000", "180 см / 74,5 кг",
                      "Не состоит в браке", "Не курит", "Не употребляет", "ivan@example.org",
                      "Москва", "Музыка", "Конфиденциально", "icons/subject.svg"]:
            self.assertContains(page, value)
        self.assertNotContains(page, self.author.phone)
        self.assertEqual(page.context["age"], 25)
        with patch("pages.views.timezone.localdate", return_value=date(2026, 3, 22)):
            updated = self.client.get("/profile/")
        self.assertEqual(updated.context["age"], 26)
        self.assertEqual(updated.context["signature"], page.context["signature"])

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

    def test_fund_numbers_and_pages(self):
        middle = create_archive(title="Второй", description="", created_by=self.author)
        last = create_archive(title="Третий", description="", created_by=self.friend)
        self.send("archive_delete", middle.pk)
        replacement = create_archive(title="Замена", description="", created_by=self.author)
        self.assertEqual(replacement.code, "FoundRLL-002")
        last.refresh_from_db()
        self.assertEqual(last.code, "FoundRLL-003")
        for i in range(25):
            Object.objects.create(archive=self.archive, author=self.author, title=str(i), description="Текст")
        for layout, sizes in [("cards", [11, 12, 2]), ("list", [23, 2])]:
            self.send("layout", self.archive.pk, layout=layout)
            seen = set()
            for n, size in enumerate(sizes, 1):
                page = self.client.get("/archive/", {"sheet": n})
                self.assertContains(page, 'class="add-case"', count=int(n == 1))
                self.assertContains(page, 'class="case-folder', count=size)
                seen.update(o.pk for o in page.context["memberships"][0].entries)
            self.assertEqual(len(seen), 25)

    def test_public_preview(self):
        from archive.models import AccessApplication
        from django.utils import timezone
        url = reverse("search") + "?number=" + self.archive.code
        self.client.force_login(self.friend.user)
        self.assertContains(self.client.get(url), "СКРЫТ ПОЛЬЗОВАТЕЛЕМ")
        self.assertNotContains(self.client.get(url), self.archive.title)
        self.assertEqual(self.client.post(reverse("apply", args=[self.archive.pk])).status_code, 404)
        self.client.force_login(self.user)
        self.send("archive_edit", self.archive.pk, title="Открытый", discoverable="on")
        for i in range(7):
            obj = Object.objects.create(archive=self.archive, author=self.author, title=f"Запись {i}",
                status="registered", registered_at=timezone.now(), photo=photo(), description="Проверка")
        self.client.force_login(self.friend.user)
        page = self.client.get(url)
        self.assertContains(page, 'class="case-folder', count=6)
        self.assertNotContains(page, "Запись 0")
        thumb = reverse("thumbnail", args=[self.archive.pk, obj.pk])
        self.assertContains(page, thumb)
        self.assertEqual(self.client.get(thumb)["Content-Type"], "image/jpeg")
        self.assertEqual(self.client.get(reverse("cover", args=[obj.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("detail", args=[obj.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("members", args=[self.archive.pk])).status_code, 404)
        self.send("apply", self.archive.pk)
        self.send("apply", self.archive.pk)
        row = AccessApplication.objects.get()
        self.client.force_login(self.user)
        self.assertContains(self.client.get(reverse("notifications")), "Заявка в наблюдатели")
        self.send("review", self.archive.pk, row.pk, action="accept")
        self.assertEqual(Membership.objects.get(subject=self.friend).role, "observer")
        self.send("archive_edit", self.archive.pk, title="Закрытый")
        self.assertEqual(self.client.get(thumb).status_code, 404)

    def test_directory(self):
        self.friend.avatar = photo()
        self.friend.hobbies = "Скрипка"
        self.friend.save()
        page = self.client.get(reverse("search"), {"number": self.friend.personal_number})
        path = reverse("directory", args=[self.friend.pk])
        self.assertContains(page, path)
        self.assertContains(page, reverse("directory_photo", args=[self.friend.pk]))
        self.assertContains(self.client.get(path), "Скрипка")
        self.assertNotContains(self.client.get(path), "Удалить профиль")
        self.assertContains(self.client.get(reverse("settings")), "Настройки")

    def test_profile_privacy(self):
        from .models import Friendship
        from .privacy import FIELDS
        self.author.avatar = photo()
        self.author.first_name = "HiddenName"
        self.author.hometown = "FriendTown"
        self.author.hobbies = "VisibleHobby"
        self.author.email = "hidden@domain.test"
        self.author.save()
        values = {key: "private" for key in FIELDS}
        values.update(hometown="friends", avatar="friends", hobbies="all")
        self.send("settings", **values)
        self.assertContains(self.client.get("/profile/"), "HiddenName")
        self.client.force_login(self.friend.user)
        path = reverse("directory", args=[self.author.pk])
        image = reverse("directory_photo", args=[self.author.pk])
        relation = Friendship.objects.create(sender=self.author, recipient=self.friend)
        page = self.client.get(path)
        self.assertContains(page, "VisibleHobby")
        for value in ["FriendTown", "HiddenName", self.author.email, image]:
            self.assertNotContains(page, value)
        self.assertNotContains(self.client.get("/search/", {"number":self.author.personal_number}), "HiddenName")
        self.assertEqual(self.client.get(image).status_code, 404)
        relation.accepted = True
        relation.save()
        self.assertContains(self.client.get(path), "FriendTown")
        self.assertNotContains(self.client.get(path), "HiddenName")
        response = self.client.get(image)
        self.assertEqual(response.status_code, 200)
        response.close()
        relation.delete()
        self.assertEqual(self.client.get(image).status_code, 404)

    def test_live_filters_and_permissions(self):
        for title, danger in [("Лето", "alpha"), ("Лего", "gamma"), ("Дрова", "beta")]:
            obj = Object.objects.create(archive=self.archive, author=self.author, title=title,
                                        description="Описание", danger=danger)
        page = self.client.get("/archive/", {"q": "ле"})
        self.assertContains(page, "Лето")
        self.assertContains(page, "Лего")
        self.assertNotContains(page, "Дрова")
        self.assertEqual(page.context["memberships"][0].stats["total"], 3)
        page = self.client.get("/archive/", {"q": "ле", "state":"draft", "risk":"gamma"},
                               HTTP_X_ARCHIVE=str(self.archive.pk))
        self.assertContains(page, "Лего")
        self.assertNotContains(page, "Лето")
        self.assertNotContains(page, "<html")
        self.assertContains(page, "case-actions")
        obj.status = "registered"
        obj.personal_number = "RLL-009"
        obj.save()
        Membership.objects.create(subject=self.friend, archive=self.archive)
        self.client.force_login(self.friend.user)
        page = self.client.get("/archive/", {"q":"rll-009"})
        self.assertContains(page, "Дрова")
        self.assertNotContains(page, "case-actions")
        self.assertEqual(page.context["memberships"][0].stats["total"], 1)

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
