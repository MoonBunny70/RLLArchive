from django import forms
from django.db.models import Q
from django.http import Http404

from .models import Friendship

FIELDS = {
    "avatar": "Фотография", "first_name": "Имя", "last_name": "Фамилия", "patronymic": "Отчество",
    "profile_status": "Личный статус", "registered_at": "Дата регистрации", "status": "Статус профиля",
    "birth_date": "Дата рождения", "age": "Возраст", "gender": "Пол",
    "height": "Рост", "weight": "Вес", "phone": "Телефон", "email": "Почта",
    "marital_status": "Семейное положение", "hometown": "Родной город",
    "smoking_attitude": "Отношение к курению", "alcohol_attitude": "Отношение к алкоголю",
    "hobbies": "Хобби",
}
LEVELS = [("all", "Всем"), ("friends", "Друзьям"), ("private", "Засекречено")]


def default(key):
    return "private" if key in ("phone", "email") else "all"


class PrivacyForm(forms.Form):
    def __init__(self, data, person):
        super().__init__(data)
        for key, label in FIELDS.items():
            self.fields[key] = forms.ChoiceField(label=label, choices=LEVELS, widget=forms.RadioSelect,
                initial=person.privacy.get(key, default(key)))


def visible(request, person, key):
    if not person or not request or not request.user.is_authenticated:
        return False
    if person.user_id == request.user.pk:
        return True
    level = person.privacy.get(key, default(key))
    if level != "friends":
        return level == "all"
    if not hasattr(request, "_friend_ids"):
        pairs = Friendship.objects.filter(Q(sender__user=request.user) | Q(recipient__user=request.user),
            accepted=True, sender__status="active", recipient__status="active")
        request._friend_ids = {pk for pair in pairs.values_list("sender_id", "recipient_id") for pk in pair}
    return person.pk in request._friend_ids


def avatar_file(request, person):
    if not visible(request, person, "avatar"):
        raise Http404
    return person.avatar


def name(request, person):
    if not person:
        return ""
    return " ".join(getattr(person, key) for key in ("first_name", "last_name")
                    if visible(request, person, key)) or "Засекречено"
