from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models.signals import pre_delete
from django.dispatch import receiver


class SubjectCounter(models.Model):
    prefix = models.CharField(max_length=1, primary_key=True)
    last_number = models.PositiveIntegerField(default=0)


# Create your models here.
class Subject(models.Model):
    privacy = models.JSONField(default=dict, blank=True, editable=False)
    class Gender(models.TextChoices):
        MALE = "M", "Мужской"
        FEMALE = "W", "Женский"

    class Status(models.TextChoices):
        ACTIVE = "active", "Активен"
        ARCHIVED = "archived", "Архивирован"

    class MaritalStatus(models.TextChoices):
        SINGLE = "single", "Не состоит в браке"
        MARRIED = "married", "В браке"
        DIVORCED = "divorced", "Разведён(а)"
        WIDOWED = "widowed", "Вдовец/вдова"

    class SmokingAttitude(models.TextChoices):
        NEVER = "never", "Не курит"
        FORMER = "former", "Бывший курильщик"
        SMOKER = "smoker", "Курит"

    class AlcoholAttitude(models.TextChoices):
        NEVER = "never", "Не употребляет"
        SOMETIMES = "sometimes", "Иногда употребляет"
        REGULAR = "regular", "Регулярно употребляет"

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        blank=True, null=True, related_name="subject", verbose_name="Аккаунт",
    )
    profile_status = models.CharField("Статус профиля", max_length=200, blank=True)
    avatar = models.ImageField(upload_to="avatars/", blank=True, verbose_name="Аватар")

    first_name = models.CharField(
        max_length=20,
        verbose_name="Имя",
    )

    last_name = models.CharField(
        max_length=20,
        verbose_name="Фамилия",
    )

    patronymic = models.CharField(
        max_length=20,
        blank=True,
        verbose_name="Отчество",
    )

    personal_number = models.CharField(
        max_length=10,
        unique=True, editable=False,
        verbose_name="Личный номер",
    )

    registered_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Дата регистрации",
    )

    birth_date = models.DateField(blank=True, null=True,
        verbose_name="Дата рождения",
    )

    gender = models.CharField(
        max_length=1,
        choices=Gender.choices,
        verbose_name="Пол",
    )

    height = models.DecimalField(
        max_digits=4,
        decimal_places=1,
        blank=True,
        null=True,
        verbose_name="Рост",
    )

    weight = models.DecimalField(
        max_digits=4,
        decimal_places=1,
        blank=True,
        null=True,
        verbose_name="Вес",
    )

    phone = models.CharField(
        max_length=20,
        blank=True,
        verbose_name="Телефон",
    )

    email = models.EmailField(blank=True,
        verbose_name="Почта",
    )

    marital_status = models.CharField(
        max_length=20,
        choices=MaritalStatus.choices,
        blank=True,
        verbose_name="Семейное положение",
    )

    hometown = models.CharField(
        max_length=80,
        blank=True,
        verbose_name="Родной город",
    )

    smoking_attitude = models.CharField(
        max_length=20,
        choices=SmokingAttitude.choices,
        blank=True,
        verbose_name="Отношение к курению",
    )

    alcohol_attitude = models.CharField(
        max_length=20,
        choices=AlcoholAttitude.choices,
        blank=True,
        verbose_name="Отношение к алкоголю",
    )

    hobbies = models.TextField(
        blank=True,
        verbose_name="Хобби",
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ACTIVE,
        verbose_name="Статус",
    )

    class Meta:
        verbose_name = 'Субъект'
        verbose_name_plural = 'Субъекты'
        ordering = ['personal_number']

    @transaction.atomic
    def save(self, *args, **kwargs):
        if self._state.adding:
            counter, _ = SubjectCounter.objects.select_for_update().get_or_create(prefix=self.gender)
            counter.last_number += 1
            counter.save(update_fields=["last_number"])
            self.personal_number = f"{self.gender}-{counter.last_number:03d}"
        elif Subject.objects.exclude(personal_number=self.personal_number).filter(pk=self.pk).exists():
            raise ValidationError("Личный номер нельзя менять.")
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Субъект {self.personal_number}"



@receiver(pre_delete, sender=Subject)
def prevent_delete(sender, instance, **kwargs):
    raise models.ProtectedError("Субъектов можно только архивировать.", [instance])
