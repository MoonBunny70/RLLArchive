from django.contrib import admin

from .models import (
    Archive,
    Object,
    Media,
    Artifact,
    Visualization,
    Transcript,
    Membership
)

from .services import register_object


@admin.register(Archive)
class ArchiveAdmin(admin.ModelAdmin):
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
class ObjectAdmin(admin.ModelAdmin):
    list_display = (
        "personal_number",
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
                "author",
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
class MediaAdmin(admin.ModelAdmin):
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
class ArtifactAdmin(admin.ModelAdmin):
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
class VisualizationAdmin(admin.ModelAdmin):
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
class TranscriptAdmin(admin.ModelAdmin):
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
        "objects",
    )


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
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
