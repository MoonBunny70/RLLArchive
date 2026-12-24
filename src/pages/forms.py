from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.db import transaction

from accounts.models import Subject
from archive.services import create_archive


class RegistrationForm(UserCreationForm):
    first_name = forms.CharField(label="Имя", max_length=20)
    last_name = forms.CharField(label="Фамилия", max_length=20)
    gender = forms.ChoiceField(label="Пол", choices=Subject.Gender.choices)
    email = forms.EmailField(label="Электронная почта")

    @transaction.atomic
    def register(self):
        user = self.save(commit=False)
        user.first_name = self.cleaned_data["first_name"]
        user.last_name = self.cleaned_data["last_name"]
        user.email = self.cleaned_data["email"]
        user.save()
        subject = Subject.objects.create(
            user=user, first_name=user.first_name, last_name=user.last_name,
            gender=self.cleaned_data["gender"], email=user.email,
        )
        create_archive(title="Общие воспоминания", description="", created_by=subject)
        return user
