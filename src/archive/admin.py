from django.contrib import admin

from .models import Object, Media, Artifact, Visualization, Transcript


# Register your models here.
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

    readonly_fields = (
        "fixation_date",
        "updated_at",
    )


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
