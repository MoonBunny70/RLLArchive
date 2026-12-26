from pathlib import Path

from django import forms
from django.db.models import Q
from django.utils import timezone

from accounts.models import Subject
from archive.models import Archive, Artifact, Media, Membership, Object, Transcript, Visualization


class ProfileForm(forms.ModelForm):
    avatar = forms.ImageField(label="Новая фотография", required=False,
                              widget=forms.FileInput(attrs={"accept": "image/png,image/jpeg,image/webp"}))
    remove_avatar = forms.BooleanField(label="Убрать фотографию", required=False)

    class Meta:
        model = Subject
        fields = ("last_name", "first_name", "patronymic", "avatar", "remove_avatar", "profile_status",
                  "birth_date", "height", "weight", "email", "marital_status", "hometown",
                  "smoking_attitude", "alcohol_attitude", "hobbies")
        labels = {"height": "Рост, см", "weight": "Вес, кг", "profile_status": "Личный статус"}
        help_texts = {"profile_status": "Этот текст видят участники архива, открывшие ваше досье."}
        widgets = {
            "profile_status": forms.Textarea(attrs={"rows": 3, "maxlength": 200}),
            "birth_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "hobbies": forms.Textarea(attrs={"rows": 3}),
        }

    def clean_birth_date(self):
        birth = self.cleaned_data.get("birth_date")
        if birth and birth > timezone.localdate():
            raise forms.ValidationError("Дата рождения не может быть в будущем.")
        return birth

    def clean_avatar(self):
        image = self.cleaned_data["avatar"]
        if "avatar" in self.files:
            if image.size > 5 * 1024**2 or image.image.format not in {"JPEG", "PNG", "WEBP"}:
                raise forms.ValidationError("Выберите JPG, PNG или WebP до 5 МБ.")
            if image.image.width * image.image.height > 24000000:
                raise forms.ValidationError("Максимальный размер фотографии — 24 мегапикселя.")
        return image

    def clean(self):
        data = super().clean()
        if data.get("remove_avatar"):
            if "avatar" in self.files:
                raise forms.ValidationError("Выберите замену или удаление фотографии.")
            data["avatar"] = False
        return data


class ArchiveForm(forms.ModelForm):
    class Meta:
        model = Archive
        fields = ("title", "description")


class GuestForm(forms.ModelForm):
    class Meta:
        model = Subject
        fields = ("first_name", "last_name", "gender")


class PeopleField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.personal_number} · {obj.first_name} {obj.last_name}"


class ObjectForm(forms.ModelForm):
    remove_photo = forms.BooleanField(required=False, label="Убрать фото объекта")
    participants = PeopleField(queryset=Subject.objects.none(), label="Участники события",
                               required=False, widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = Object
        fields = ("title", "event_date", "description", "photo", "remove_photo", "participants",
                  "recommendations", "related_objects", "danger", "open_proposals")
        widgets = {
            "photo": forms.FileInput(attrs={"accept": "image/png,image/jpeg,image/webp"}),
            "event_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "description": forms.Textarea(attrs={"rows": 5}),
            "recommendations": forms.Textarea(attrs={"rows": 3}),
            "related_objects": forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        obj = self.instance
        self.fields["title"].help_text = "До 40 символов."
        self.fields["danger"].required = False
        self.fields["photo"].help_text = "Обложка карточки в архиве. JPG, PNG или WebP до 10 МБ."
        if not obj.photo:
            self.fields.pop("remove_photo")
        if obj.status != "draft":
            self.fields.pop("open_proposals")
        people = Q(archive_memberships__archive=obj.archive, archive_memberships__status="active",
                   status="active")
        if obj.pk:
            people |= Q(pk__in=obj.participants.values("pk"))
        self.fields["participants"].queryset = Subject.objects.filter(people).distinct()
        self.fields["related_objects"].queryset = Object.objects.filter(
            archive=obj.archive, status="registered").exclude(pk=obj.pk)

    def clean_danger(self):
        return self.cleaned_data["danger"] or self.instance.danger

    def clean(self):
        data = super().clean()
        if data.get("remove_photo"):
            if self.files.get("photo"):
                raise forms.ValidationError("Выберите удаление или замену обложки.")
            data["photo"] = False
        photo = data.get("photo")
        if photo and self.files.get("photo") and (photo.size > 10 * 1024**2 or
                                                 photo.image.format not in {"JPEG", "PNG", "WEBP"}):
            self.add_error("photo", "Выберите JPG, PNG или WebP до 10 МБ.")
        return data

    def clean_participants(self):
        people = self.cleaned_data["participants"]
        if self.instance.status == "registered" and people.count() < 2:
            raise forms.ValidationError("Для досье нужны минимум два участника.")
        return people

    def _save_m2m(self):
        # Add replacements first so a registered object never drops below two participants.
        participants = self.cleaned_data.pop("participants")
        self.instance.participants.add(*participants)
        self.instance.participants.set(participants)
        links = self.cleaned_data.pop("related_objects")
        allowed = self.fields["related_objects"].queryset
        self.instance.related_objects.remove(*self.instance.related_objects.filter(pk__in=allowed).exclude(pk__in=links))
        self.instance.related_objects.add(*links)
        super()._save_m2m()


class TranscriptForm(forms.ModelForm):
    class Meta:
        model = Transcript
        fields = ("name", "content")
        widgets = {"content": forms.Textarea(attrs={"rows": 8})}


class VisualizationForm(forms.ModelForm):
    class Meta:
        model = Visualization
        fields = ("text", "artifacts", "references", "media")
        widgets = {
            "text": forms.Textarea(attrs={"rows": 6}),
            "media": forms.CheckboxSelectMultiple,
            "artifacts": forms.CheckboxSelectMultiple,
            "references": forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        obj = self.instance.object
        self.fields["artifacts"].queryset = obj.artifacts.filter(media=None)
        self.fields["references"].queryset = obj.related_objects.filter(archive=obj.archive, status="registered")
        self.fields["references"].help_text = "Сначала укажите связанные объекты в основной форме досье."
        self.fields["media"].queryset = obj.media_files.filter(artifacts__object=obj)
        self.fields["media"].help_text = "Сначала добавьте медиа и соответствующий артефакт."


class ArtifactForm(forms.ModelForm):
    class Meta:
        model = Artifact
        fields = ("artifact_type", "media", "description")
        widgets = {"description": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields.pop("media")
        else:
            self.fields["media"].queryset = self.instance.object.media_files.filter(artifacts__isnull=True)
            self.fields["media"].help_text = "Для медиа тип артефакта должен совпадать с типом файла."


class MediaForm(forms.ModelForm):
    class Meta:
        model = Media
        fields = ("media_type", "file")
        widgets = {"file": forms.FileInput}
        help_texts = {"file": "До 50 МБ. Фото JPG, PNG, GIF, WebP. Аудио MP3, WAV, OGG, M4A. Видео MP4, WebM, MOV."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields.pop("media_type")
            self.fields["file"].label = "Заменить файл"

    def clean_file(self):
        upload = self.files.get("file")
        if not upload:
            raise forms.ValidationError("Выберите файл.")
        kind = self.cleaned_data.get("media_type", self.instance.media_type)
        formats = {"image": {"jpg", "jpeg", "png", "gif", "webp"},
                   "audio": {"wav", "mp3", "ogg", "m4a"}, "video": {"mp4", "webm", "mov"}}
        if upload.size > 50 * 1024**2 or Path(upload.name).suffix[1:].lower() not in formats.get(kind, set()):
            raise forms.ValidationError("Проверьте тип и размер файла.")
        if kind == "image":
            forms.ImageField().clean(upload)
        return upload


class InvitationForm(forms.Form):
    role = forms.ChoiceField(label="Роль", choices=[
        ("observer", "Наблюдатель"), ("junior", "Младший держатель")])
    method = forms.ChoiceField(label="Способ отправки", choices=[("link", "Приватная ссылка"), ("email", "Email")])
    email = forms.EmailField(required=False, label="Email получателя")
    days = forms.IntegerField(label="Срок действия в днях", initial=7, min_value=1, max_value=30)
    guest = forms.ModelChoiceField(label="Связать с субъектом без аккаунта", required=False,
                                   queryset=Subject.objects.none(), empty_label="Новый участник")
    username = forms.CharField(label="Логин получателя для адресной ссылки", max_length=150, required=False)

    def __init__(self, *args, archive, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["guest"].queryset = Subject.objects.filter(
            user=None, status="active", archive_memberships__archive=archive,
            archive_memberships__status="active", archive_memberships__role="observer")

    def clean(self):
        data = super().clean()
        method = data.pop("method", None)
        username = data.pop("username", "")
        if method == "email" and not data.get("email"):
            self.add_error("email", "Укажите адрес.")
        if method == "link" and data.get("email"):
            self.add_error("email", "Для отправки письма выберите Email.")
        if username:
            data["recipient"] = Subject.objects.filter(user__username=username, status="active").first()
            if not data["recipient"]:
                self.add_error("username", "Активный профиль не найден.")
        if data.get("guest") and not (username or data.get("email")):
            self.add_error("guest", "Для привязки нужен логин получателя или приглашение по почте.")
        return data


class InviteProposalForm(forms.Form):
    email = forms.EmailField(label="Email нового наблюдателя")


class ProposalForm(ObjectForm):
    existing = forms.ModelMultipleChoiceField(label="Использовать медиа этого черновика как артефакты",
                                               queryset=Media.objects.none(), required=False,
                                               widget=forms.CheckboxSelectMultiple)
    attachment = forms.FileField(label="Новое вложение для артефакта", required=False)
    kind = forms.ChoiceField(label="Тип вложения", choices=Media.MediaType.choices, required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        obj = self.instance
        if obj.pk:
            self.fields["existing"].queryset = obj.media_files.all()
            self.fields.pop("open_proposals", None)
        else:
            self.fields.pop("existing")

    def clean(self):
        data = super().clean()
        if data.get("attachment"):
            check = MediaForm({"media_type": data.get("kind")}, {"file": data["attachment"]},
                              instance=Media(object=self.instance))
            if not check.is_valid():
                self.add_error("attachment", "Проверьте тип и формат вложения. Максимум 50 МБ.")
        return data

    def proposal(self):
        values = self.cleaned_data
        data = {k: values.get(k, "") for k in ("title", "description", "recommendations", "danger")}
        data["event_date"] = str(values.get("event_date") or "")
        data["open_proposals"] = values.get("open_proposals", self.instance.open_proposals)
        data["remove_photo"] = values.get("remove_photo", False)
        for key in ("participants", "related_objects"):
            data[key] = list(values[key].values_list("pk", flat=True))
        uploads = []
        if "photo" in self.files:
            uploads.append(("cover", self.files["photo"]))
        if values.get("attachment"):
            uploads.append((values["kind"], values["attachment"]))
        return data, uploads, values.get("existing", [])
