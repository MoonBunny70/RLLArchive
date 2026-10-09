from django.contrib import admin

from .models import Subject


# Register your models here.
@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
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
