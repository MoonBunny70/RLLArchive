from django.db import models


# Create your models here.
class ArchiveCounter(models.Model):
    archive = models.OneToOneField(
        "archive.Archive",
        on_delete=models.PROTECT,
        related_name="counter",
        verbose_name="Архив",
    )

    last_number = models.PositiveIntegerField(
        default=0,
        verbose_name="Последний выданный номер",
    )

    class Meta:
        verbose_name = "Счётчик архива"
        verbose_name_plural = "Счётчики архива"

    def __str__(self):
        return f"{self.archive}: {self.last_number}"


class Archive(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Активный"
        ARCHIVED = "archived", "Архивный"

    title = models.CharField(
        max_length=30,
        verbose_name="Название архива",
    )
    description = models.TextField(
        blank=True,
        verbose_name="Описание",
    )
    created_by = models.ForeignKey(
        "accounts.Subject",
        on_delete=models.PROTECT,
        related_name="created_archives",
        verbose_name="Создатель архива",
    )
    created_at = models.DateField(
        auto_now_add=True,
        verbose_name="Дата создания"
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ACTIVE,
        verbose_name="Статус",
    )

    class Meta:
        verbose_name = "Архив"
        verbose_name_plural = "Архивы"
        ordering = ["title"]

    def __str__(self):
        return self.title


class Object(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Черновик"
        REGISTERED = "registered", "Зарегистрирован"
        ARCHIVED = "archived", "Архивный"

    author = models.ForeignKey(
        "accounts.Subject",
        on_delete=models.PROTECT,
        related_name="created_objects",
        verbose_name="Автор записи",
    )
    archive = models.ForeignKey(
        "archive.Archive",
        on_delete=models.PROTECT,
        related_name="archive_objects",
        verbose_name="Архив",
    )

    fixation_date = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Дата фиксации",
    )
    updated_at = models.DateTimeField(
        auto_now=True,
        verbose_name="Дата последнего изменения",
    )

    personal_number = models.CharField(
        max_length=10,
        # unique=True,
        default=None,
        blank=True,
        null=True,
        verbose_name="Личный номер",
    )

    title = models.CharField(
        max_length=20,
        verbose_name="Название",
    )
    description = models.TextField(
        verbose_name="Описание",
    )

    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.DRAFT,
        verbose_name="Статус",
    )

    class Meta:
        verbose_name = 'Объект'
        verbose_name_plural = 'Объекты'
        ordering = ['personal_number', 'title']
        constraints = [
            models.UniqueConstraint(
                fields=["archive", "personal_number"],
                name="unique_object_number_per_archive",
            ),
        ]

    def __str__(self):
        return f"{self.personal_number}: {self.title}"


class Media(models.Model):
    class MediaType(models.TextChoices):
        IMAGE = "image", "Изображение"
        AUDIO = "audio", "Аудио"
        VIDEO = "video", "Видео"

    personal_number = models.CharField(
        max_length=10,
        unique=True,
        verbose_name="Личный номер",
    )

    media_type = models.CharField(
        max_length=10,
        choices=MediaType.choices,
        verbose_name="Тип медиа",
    )

    file = models.FileField(
        upload_to="archive/media/%Y/%m/",
        verbose_name="Файл",
    )

    object = models.ForeignKey(
        "archive.Object",
        on_delete=models.PROTECT,
        related_name="media_files",
        blank=True,
        null=True,
        verbose_name="Объект",
    )

    class Meta:
        verbose_name = 'Медиа'
        verbose_name_plural = 'Медиа'
        ordering = ['personal_number']

    def __str__(self):
        return f"{self.personal_number} (фунция типа)"


class Artifact(models.Model):
    class ArtifactType(models.TextChoices):
        ITEM = "item", "Предмет"
        TOY = "toy", "Плюшевая игрушка"

        DOCUMENT = "document", "Документ"
        IMAGE = "image", "Изображение"
        AUDIO = "audio", "Аудиозапись"
        VIDEO = "video", "Видеозапись"
        OTHER = "other", "Другое"

    personal_number = models.CharField(
        max_length=10,
        unique=True,
        verbose_name="Личный номер",
    )

    artifact_type = models.CharField(
        max_length=15,
        choices=ArtifactType.choices,
        verbose_name="Тип артефакта",
    )

    description = models.TextField(
        verbose_name="Описание",
    )

    object = models.ForeignKey(
        "archive.Object",
        on_delete=models.PROTECT,
        related_name="artifacts",
        verbose_name="Объект",
    )

    media = models.ForeignKey(
        "archive.Media",
        on_delete=models.PROTECT,
        related_name="artifacts",
        blank=True,
        null=True,
        verbose_name="Связанное медиа",
    )

    class Meta:
        verbose_name = 'Артефакт'
        verbose_name_plural = 'Артефакты'
        ordering = ['personal_number']

    def __str__(self):
        return f"{self.personal_number}: функция типа"


class Visualization(models.Model):
    text = models.TextField(
        verbose_name="Текст визуализации",
    )

    object = models.OneToOneField(
        "archive.Object",
        on_delete=models.PROTECT,
        related_name="visualization",
        verbose_name="Объект",
    )

    media = models.ManyToManyField(
        "archive.Media",
        blank=True,
        related_name="visualizations",
        verbose_name="Медиафайлы",
    )

    class Meta:
        verbose_name = 'Визуализаия'
        verbose_name_plural = 'Визуализации'
        ordering = ['object']

    def __str__(self):
        return f"Визуализация: {self.object.personal_number}"


class Transcript(models.Model):
    name = models.CharField(
        max_length=50,
        verbose_name="Название",
    )

    fixation_date = models.DateTimeField(
        auto_now_add=True,
        verbose_name="Дата фиксации",
    )

    content = models.TextField(
        verbose_name="Содержание",
    )

    objects = models.ManyToManyField(
        "archive.Object",
        blank=True,
        related_name="transcripts",
        verbose_name="Связанные объекты",
    )

    class Meta:
        verbose_name = 'Стенограмма'
        verbose_name_plural = 'Стенограммы'
        ordering = ['name']

    def __str__(self):
        return self.name


# Участие в архиве
class Membership(models.Model):
    class Role(models.TextChoices):
        SENIOR = "senior", "Старший держатель"
        JUNIOR = "junior", "Младший держатель"
        OBSERVER = "observer", "Наблюдатель"

    class Status(models.TextChoices):
        ACTIVE = "active", "Активный"
        SUSPENDED = "suspended", "Доступ приостановлен"
        ENDED = "ended", "Участие завершено"

    archive = models.ForeignKey(
        "archive.Archive",
        on_delete=models.PROTECT,
        related_name="archive_memberships",
        verbose_name="Архив",
    )
    subject = models.ForeignKey(
        "accounts.Subject",
        on_delete=models.PROTECT,
        related_name="archive_memberships",
        verbose_name="Участник"
    )

    role = models.CharField(
        max_length=10,
        choices=Role.choices,
        default=Role.OBSERVER,
        verbose_name="Роль",
    )
    status = models.CharField(
        max_length=10,
        choices=Status.choices,
        default=Status.ACTIVE,
        verbose_name="Статус участия",
    )

    joined_at = models.DateField(
        auto_now_add=True,
        verbose_name="Дата вступления"
    )

    can_manage_standing_permissions = models.BooleanField(
        default=False,
        verbose_name="Может управлять постоянными разрешениями",
    )

    class Meta:
        verbose_name = "Участие в архиве"
        verbose_name_plural = "Участие в архивах"
        # Уникальность значения полей в БД
        constraints = [
            models.UniqueConstraint(
                fields=["archive", "subject"],
                name="unique_archive_subject_membership"
            )
        ]

    def __str__(self):
        return f"{self.subject} | {self.archive} | Функция нахождения роли"
