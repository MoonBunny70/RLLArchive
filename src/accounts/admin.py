from django.contrib import admin

from .models import Subject


# Register your models here.
@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    def get_readonly_fields(self, request, obj=None):
        fields = ("personal_number",)
        return fields if request.user.is_superuser else fields + ("user",)

    def has_delete_permission(self, request, obj=None):
        return False

    list_display = (
        "personal_number",
        "last_name",
        "first_name",
        "gender",
        "birth_date",
        "email",
        "status",
    )

    search_fields = (
        "personal_number",
        "last_name",
        "first_name",
        "email",
    )

    list_filter = (
        "gender",
        "status",
    )
