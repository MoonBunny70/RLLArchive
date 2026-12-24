from pathlib import Path

from django import forms
from django.db.models import Q

from accounts.models import Subject
from archive.models import Archive, Artifact, Media, Membership, Object, Transcript, Visualization


class ProfileForm(forms.ModelForm):
    avatar = forms.ImageField(label="Новая фотография", required=False,
                              widget=forms.FileInput(attrs={"accept": "image/png,image/jpeg,image/webp"}))
    remove_avatar = forms.BooleanField(label="Убрать фотографию", required=False)

    class Meta:
        model = Subject
        fields = ("first_name", "last_name", "patronymic", "profile_status", "avatar",
                  "remove_avatar", "email", "birth_date", "hometown", "hobbies", "phone",
                  "height", "weight", "marital_status", "smoking_attitude", "alcohol_attitude")
        widgets = {
            "profile_status": forms.Textarea(attrs={"rows": 3, "maxlength": 200}),
            "birth_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "hobbies": forms.Textarea(attrs={"rows": 3}),
        }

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


class MemberForm(forms.Form):
    username = forms.CharField(label="Логин участника", max_length=150)
    number = forms.CharField(label="Личный номер", max_length=10)
    role = forms.ChoiceField(label="Роль", choices=[
        (Membership.Role.OBSERVER, "Наблюдатель"), (Membership.Role.JUNIOR, "Младший держатель")])

    def clean(self):
        data = super().clean()
        if "username" in data and "number" in data:
            self.person = Subject.objects.filter(
                user__username=data["username"], user__is_active=True,
                personal_number=data["number"].upper(), status=Subject.Status.ACTIVE).first()
            if not self.person:
                raise forms.ValidationError("Проверьте логин и личный номер участника.")
        return data


class GuestForm(forms.ModelForm):
    class Meta:
        model = Subject
        fields = ("first_name", "last_name", "gender")


class PeopleField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.personal_number} · {obj.first_name} {obj.last_name}"


class ObjectForm(forms.ModelForm):
    participants = PeopleField(queryset=Subject.objects.none(), label="Участники события",
                               required=False, widget=forms.CheckboxSelectMultiple)

    class Meta:
        model = Object
        fields = ("title", "event_date", "description", "participants", "recommendations", "related_objects")
        widgets = {
            "event_date": forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
            "description": forms.Textarea(attrs={"rows": 5}),
            "recommendations": forms.Textarea(attrs={"rows": 3}),
            "related_objects": forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        obj = self.instance
        people = Q(archive_memberships__archive=obj.archive, archive_memberships__status="active",
                   status="active")
        if obj.pk:
            people |= Q(pk__in=obj.participants.values("pk"))
        self.fields["participants"].queryset = Subject.objects.filter(people).distinct()
        self.fields["related_objects"].queryset = Object.objects.filter(
            archive=obj.archive, status="registered").exclude(pk=obj.pk)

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
        fields = ("text", "media")
        widgets = {"media": forms.CheckboxSelectMultiple, "text": forms.Textarea(attrs={"rows": 6})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        obj = self.instance.object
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
