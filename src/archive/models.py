from django.db import models


# Create your models here.
class ArchiveCounter(models.Model):
    name = models.CharField(
        max_length=25,
        unique=True,
        verbose_name="Название счётчика",
    )

    last_number = models.PositiveIntegerField(
        default=0,
        verbose_name="Последний выданный номер",
    )

    class Meta:
        verbose_name = "Счётчик архива"
        verbose_name_plural = "Счётчики архива"

    def __str__(self):
        return f"{self.name}: {self.last_number}"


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
        unique=True,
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
