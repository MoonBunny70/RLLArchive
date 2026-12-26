from django.contrib import admin
from django import forms

from .models import (
    Archive,
    Object,
    Media,
    Artifact,
    Visualization,
    Transcript,
    Membership
)

from .services import initialize_archive, register_object


class ArchiveStaff(admin.ModelAdmin):
    """The back office spans all archives and is restricted to system admins."""
    def has_module_permission(self, request):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser

    has_add_permission = has_change_permission = has_delete_permission = has_view_permission


class ObjectForm(forms.ModelForm):
    def clean(self):
        data = super().clean()
        links = data.get("related_objects")
        if links is not None and (links.filter(pk=self.instance.pk).exists()
                                  or links.exclude(archive=data.get("archive", self.instance.archive_id)).exists()):
            raise forms.ValidationError("Связи допустимы только с другими объектами своего архива.")
        people = data.get("participants")
        if self.instance.status != Object.Status.DRAFT and people is not None and (
                people.count() < 2 or self.instance.participants.exclude(pk__in=people).exists()):
            raise forms.ValidationError("Нельзя удалять участников зарегистрированного объекта.")
        return data


class VisualizationForm(forms.ModelForm):
    text = forms.CharField(label="Общий текст визуализации", widget=forms.Textarea, required=False)

    def clean(self):
        data = super().clean()
        obj = data.get("object", self.instance.object if self.instance.pk else None)
        if not data.get("text"):
            selected = list(data.get("artifacts", []))
            selected.extend(Artifact.objects.filter(media__in=data.get("media", [])))
            if not selected or not all(item.visual_note.strip() for item in selected):
                self.add_error("text", "Добавьте общий текст или пояснения ко всем выбранным артефактам.")
        for artifact in data.get("artifacts", []):
            if artifact.object != obj or artifact.media_id:
                raise forms.ValidationError("Выберите предметы этого объекта. Для файлов используйте раздел медиа.")
        for link in data.get("references", []):
            if not obj or not obj.related_objects.filter(pk=link.pk, archive=obj.archive, status="registered").exists():
                raise forms.ValidationError("Выберите связанные досье этого архива.")
        for media in data.get("media", []):
            if media.object != obj or not media.artifacts.filter(object=obj).exists():
                raise forms.ValidationError("Выберите медиа с артефактом этого объекта.")
        return data


class TranscriptForm(forms.ModelForm):
    def clean(self):
        data = super().clean()
        links = data.get("related_objects")
        if links is not None:
            if links.exclude(archive=data.get("archive")).exists():
                raise forms.ValidationError("Объекты из другого архива недоступны.")
            if self.instance.pk:
                removed = self.instance.related_objects.exclude(pk__in=links).exclude(status="draft")
                if any(obj.transcripts.count() <= 1 for obj in removed):
                    raise forms.ValidationError("Нельзя убрать последнюю стенограмму.")
        return data


@admin.register(Archive)
class ArchiveAdmin(ArchiveStaff):
    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not change:
            initialize_archive(obj)

    def get_readonly_fields(self, request, obj=None):
        return ("created_at", "created_by") if obj else ("created_at",)

    list_display = (
        "title",
        "created_by",
        "created_at",
        "status",
    )
    search_fields = (
        "title",
        "created_by__personal_number",
    )
    list_filter = (
        "status",
        "created_at",
    )
    readonly_fields = (
        "created_at",
    )


@admin.register(Object)
class ObjectAdmin(ArchiveStaff):
    form = ObjectForm

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields + (("archive",) if obj else ())

    list_display = (
        "personal_number",
        "archive",
        "title",
        "author",
        "fixation_date",
        "status",
    )

    search_fields = (
        "personal_number",
        "title",
        "description",
    )

    list_filter = (
        "status",
        "fixation_date",
    )

    fieldsets = (
        ("Основная информация", {
            "fields": (
                "title",
                "description",
                "archive", "author", "participants", "event_date",
                "related_objects", "recommendations", "photo", "danger", "open_proposals",
            ),
        }),
        ("Архивные данные", {
            "fields": (
                "personal_number",
                "status",
                "fixation_date",
                "updated_at",
            ),
        }),
    )

    readonly_fields = (
        "fixation_date",
        "updated_at",
        "personal_number",
        "status",
    )

    @admin.action(description="Зарегистрировать выбранные объекты")
    def register_selected_objects(self, request, queryset):
        success_count = 0
        errors = []

        for obj in queryset:
            try:
                register_object(obj.pk)
                success_count += 1
            except ValueError as error:
                errors.append(f"{obj}: {error}")

        if success_count:
            self.message_user(
                request,
                f"Успешно зарегистрировано объектов: {success_count}.",
            )

        if errors:
            self.message_user(
                request,
                "Ошибки регистрации: " + "; ".join(errors),
                level="ERROR",
            )

    actions = ["register_selected_objects"]


@admin.register(Media)
class MediaAdmin(ArchiveStaff):
    def get_readonly_fields(self, request, obj=None):
        return ("object", "media_type", "personal_number") if obj else ()

    list_display = (
        "personal_number",
        "media_type",
        "object",
    )

    search_fields = (
        "personal_number",
    )

    list_filter = (
        "media_type",
    )


@admin.register(Artifact)
class ArtifactAdmin(ArchiveStaff):
    def has_delete_permission(self, request, obj=None):
        return super().has_delete_permission(request, obj) and (
            obj is None or not obj.media_id or not obj.media.visualizations.exists())

    def get_actions(self, request):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions

    def get_readonly_fields(self, request, obj=None):
        return ("object", "media", "personal_number") if obj else ()

    list_display = (
        "personal_number",
        "artifact_type",
        "object",
    )

    search_fields = (
        "personal_number",
        "description",
    )

    list_filter = (
        "personal_number",
        "artifact_type",
    )


@admin.register(Visualization)
class VisualizationAdmin(ArchiveStaff):
    def has_delete_permission(self, request, obj=None):
        return (super().has_delete_permission(request, obj) and obj is not None
                and obj.object.status == "draft")

    form = VisualizationForm

    def get_readonly_fields(self, request, obj=None):
        return ("object",) if obj else ()

    list_display = (
        "object",
        "text",
    )

    search_fields = (
        "object__personal_number",
        "object__title",
        "text",
    )

    filter_horizontal = (
        "media",
    )


@admin.register(Transcript)
class TranscriptAdmin(ArchiveStaff):
    def has_delete_permission(self, request, obj=None):
        return (super().has_delete_permission(request, obj) and obj is not None
                and not obj.related_objects.exclude(status="draft").exists())

    form = TranscriptForm
    list_display = (
        "name",
        "fixation_date",
    )

    search_fields = (
        "name",
        "content",
    )

    list_filter = (
        "fixation_date",
    )

    filter_horizontal = (
        "related_objects",
    )


@admin.register(Membership)
class MembershipAdmin(ArchiveStaff):
    list_display = (
        "archive",
        "subject",
        "role",
        "status",
        "can_manage_standing_permissions",
    )

    list_filter = (
        "role",
        "status",
    )

    search_fields = (
        "archive__title",
        "subject__personal_number",
        "subject__last_name",
        "subject__first_name",
    )
