from django.utils import timezone
from django.core.exceptions import ValidationError
from django.db import models, transaction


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


class RegistryLock(models.Model):
    """Single lock shared by all archive creators, including the admin."""


class Archive(models.Model):
    number = models.PositiveIntegerField(null=True, unique=True, editable=False)
    discoverable = models.BooleanField("Показывать архив в поиске", default=False)

    @property
    def code(self):
        return f"FoundRLL-{self.number:03d}" if self.number else ""

    LIMIT = 10

    class Status(models.TextChoices):
        ACTIVE = "active", "Активный"
        ARCHIVED = "archived", "Архивный"

    title = models.CharField(
        max_length=30,
        verbose_name="Название архива",
    )
    description = models.TextField(
        max_length=350, blank=True,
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

    def clean(self):
        if not self.created_by_id or self.status != self.Status.ACTIVE:
            return
        owned = Archive.objects.filter(created_by_id=self.created_by_id, status=self.Status.ACTIVE)
        if self.pk and owned.filter(pk=self.pk).exists():
            return
        if owned.count() >= self.LIMIT:
            raise ValidationError(f"Можно создать не более {self.LIMIT} активных архивов. Закройте один из своих архивов.")

    @transaction.atomic
    def save(self, *args, **kwargs):
        if self.status == self.Status.ACTIVE:
            from accounts.models import Subject
            Subject.objects.select_for_update().get(pk=self.created_by_id)
            self.clean()
            self._meta.get_field("description").run_validators(self.description)
            if self.number is None:
                RegistryLock.objects.select_for_update().get_or_create(pk=1)
                self.number = 1
                for n in Archive.objects.exclude(number=None).order_by("number").values_list("number", flat=True):
                    if n != self.number:
                        break
                    self.number += 1
        else:
            self.number = None
        if kwargs.get("update_fields") is not None and "status" in kwargs["update_fields"]:
            kwargs["update_fields"] = {*kwargs["update_fields"], "number"}
        super().save(*args, **kwargs)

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

    class Danger(models.TextChoices):
        ALPHA = "alpha", "Alpha"
        BETA = "beta", "Beta"
        GAMMA = "gamma", "Gamma"

    danger = models.CharField("Класс опасности", max_length=5, choices=Danger.choices, default=Danger.ALPHA)
    photo = models.ImageField("Фото объекта", blank=True, upload_to="covers/%Y/%m/")
    open_proposals = models.BooleanField("Разрешить наблюдателям предлагать правки черновика", default=False)

    participants = models.ManyToManyField(
        "accounts.Subject", related_name="events", blank=True, verbose_name="Участники")
    related_objects = models.ManyToManyField("self", blank=True, verbose_name="Связанные объекты")
    event_date = models.DateField(null=True, blank=True, verbose_name="Дата события")
    registered_at = models.DateTimeField(null=True, editable=False, verbose_name="Дата регистрации")
    recommendations = models.TextField(blank=True, verbose_name="Рекомендации исследователя")
    sequences = models.JSONField(default=dict, editable=False)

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
        default=None,
        blank=True,
        null=True,
        verbose_name="Личный номер",
    )

    title = models.CharField(
        max_length=40,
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
        return f"{self.personal_number or 'Черновик'}: {self.title}"


class Attachment(models.Model):
    """Allocate suffixes under the same row lock as registration."""
    class Meta:
        abstract = True

    @transaction.atomic
    def save(self, *args, **kwargs):
        parent = Object.objects.select_for_update().get(pk=self.object_id)
        if not self._state.adding:
            old = type(self).objects.get(pk=self.pk)
            if old.object_id != self.object_id or old.personal_number != self.personal_number:
                raise ValidationError("Нельзя менять объект или номер вложения.")
        if self._state.adding:
            if isinstance(self, Artifact) and self.media_id:
                self.personal_number = Media.objects.get(pk=self.media_id).personal_number
            else:
                base = f"{parent.personal_number or 'DRAFT'}-{self.prefix}"
                used = set(type(self).objects.filter(object=parent, personal_number__startswith=base)
                           .values_list("personal_number", flat=True))
                n = 1
                while f"{base}{n}" in used:
                    n += 1
                self.personal_number = f"{base}{n}"
        self.full_clean()
        super().save(*args, **kwargs)


class Media(Attachment):
    class MediaType(models.TextChoices):
        IMAGE = "image", "Изображение"
        AUDIO = "audio", "Аудио"
        VIDEO = "video", "Видео"

    personal_number = models.CharField(
        max_length=40,
        editable=False,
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
        verbose_name="Объект",
    )

    class Meta:
        constraints = [models.UniqueConstraint(fields=["object", "personal_number"],
                                               name="media_number_per_object")]
        verbose_name = 'Медиа'
        verbose_name_plural = 'Медиа'
        ordering = ['personal_number']

    @property
    def prefix(self):
        return {"image": "F", "audio": "A", "video": "V"}[self.media_type]

    def clean(self):
        if self.pk and Media.objects.filter(pk=self.pk).exclude(media_type=self.media_type).exists():
            raise ValidationError("Нельзя менять тип сохранённого медиа.")

    def __str__(self):
        return f"{self.personal_number} ({self.get_media_type_display()})"


class Artifact(Attachment):
    visual_note = models.TextField("Пояснение к визуализации", blank=True)

    class ArtifactType(models.TextChoices):
        ITEM = "item", "Предмет"
        TOY = "toy", "Плюшевая игрушка"

        DOCUMENT = "document", "Документ"
        IMAGE = "image", "Изображение"
        AUDIO = "audio", "Аудиозапись"
        VIDEO = "video", "Видеозапись"
        OTHER = "other", "Другое"

    personal_number = models.CharField(
        max_length=40,
        editable=False,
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
        constraints = [
            models.UniqueConstraint(fields=["object", "personal_number"], name="artifact_number_per_object"),
            models.UniqueConstraint(fields=["media"], name="one_artifact_per_media"),
        ]
        verbose_name = 'Артефакт'
        verbose_name_plural = 'Артефакты'
        ordering = ['personal_number']

    prefix = ""

    def clean(self):
        if self.media_id and (self.object_id != self.media.object_id or
                              self.artifact_type != self.media.media_type):
            raise ValidationError("Тип и объект должны совпадать с медиа.")
        if self.pk and Artifact.objects.filter(pk=self.pk).exclude(media_id=self.media_id).exists():
            raise ValidationError("Нельзя заменить привязку медиа.")

    def __str__(self):
        return f"{self.personal_number}: {self.get_artifact_type_display()}"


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

    artifacts = models.ManyToManyField(
        Artifact, blank=True, related_name="depictions", verbose_name="Артефакты на визуализации",
    )
    references = models.ManyToManyField(
        Object, blank=True, related_name="depictions", verbose_name="Объекты на визуализации",
    )

    def selected_artifacts(self):
        return self.object.artifacts.filter(
            models.Q(media=None, depictions=self) |
            models.Q(media__object=self.object, media__visualizations=self)
        ).select_related("media").distinct()

    class Meta:
        verbose_name = 'Визуализация'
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

    archive = models.ForeignKey(Archive, on_delete=models.PROTECT, verbose_name="Архив")
    related_objects = models.ManyToManyField(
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
class AccessApplication(models.Model):
    archive = models.ForeignKey(Archive, on_delete=models.CASCADE)
    subject = models.ForeignKey("accounts.Subject", on_delete=models.CASCADE)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["archive", "subject"], name="one_application")]


class Membership(models.Model):
    list_view = models.BooleanField(default=False)

    @property
    def can_write(self):
        return self.status == self.Status.ACTIVE and self.role in (self.Role.SENIOR, self.Role.JUNIOR)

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
        return f"{self.subject} | {self.archive} | {self.get_role_display()}"


class Invitation(models.Model):
    class State(models.TextChoices):
        PENDING = "pending", "Ожидает принятия"
        ACCEPTED = "accepted", "Принято"
        DECLINED = "declined", "Отклонено"
        CANCELLED = "cancelled", "Отменено"
        EXPIRED = "expired", "Истекло"

    archive = models.ForeignKey(Archive, on_delete=models.CASCADE)
    sender = models.ForeignKey("accounts.Subject", on_delete=models.PROTECT, related_name="+")
    recipient = models.ForeignKey("accounts.Subject", on_delete=models.PROTECT, null=True, related_name="+")
    guest = models.ForeignKey("accounts.Subject", on_delete=models.PROTECT, null=True, related_name="+")
    email = models.EmailField(blank=True)
    role = models.CharField(max_length=10, choices=Membership.Role.choices)
    token_hash = models.CharField(max_length=64, unique=True)
    status = models.CharField(max_length=12, choices=State.choices, default=State.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    decided_at = models.DateTimeField(null=True)


class Action(models.TextChoices):
    DRAFT = "draft", "Создание черновиков"
    GUEST = "guest", "Создание субъектов без аккаунта"
    EDIT = "edit", "Изменение чужого черновика"
    INVITE = "invite", "Приглашение наблюдателя"


class StandingPermission(models.Model):
    membership = models.ForeignKey(Membership, on_delete=models.CASCADE, related_name="grants")
    action = models.CharField(max_length=10, choices=Action.choices)
    granted_by = models.ForeignKey("accounts.Subject", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    revoked_at = models.DateTimeField(null=True)
    revoked_by = models.ForeignKey("accounts.Subject", on_delete=models.PROTECT, null=True, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["membership", "action"], condition=models.Q(revoked_at=None),
                                    name="one_active_grant"),
            models.CheckConstraint(condition=models.Q(action__in=["draft", "guest"]), name="standing_actions"),
        ]


class ApprovalRequest(models.Model):
    class State(models.TextChoices):
        PENDING = "pending", "На рассмотрении"
        APPROVED = "approved", "Одобрено"
        REJECTED = "rejected", "Отклонено"
        WITHDRAWN = "withdrawn", "Отозвано"

    archive = models.ForeignKey(Archive, on_delete=models.CASCADE)
    author = models.ForeignKey("accounts.Subject", on_delete=models.PROTECT, related_name="+")
    reviewer = models.ForeignKey("accounts.Subject", on_delete=models.PROTECT, null=True, related_name="+")
    action = models.CharField(max_length=10, choices=Action.choices)
    target = models.ForeignKey(Object, null=True, on_delete=models.SET_NULL)
    snapshot = models.DateTimeField(null=True)
    proposal = models.JSONField()
    status = models.CharField(max_length=12, choices=State.choices, default=State.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    decided_at = models.DateTimeField(null=True)
    comment = models.CharField(max_length=300, blank=True)


class ApprovalAttachment(models.Model):
    request = models.ForeignKey(ApprovalRequest, on_delete=models.CASCADE, related_name="attachments")
    media = models.ForeignKey(Media, null=True, on_delete=models.PROTECT)
    temporary = models.FileField(blank=True, upload_to="pending/%Y/%m/")
    kind = models.CharField(max_length=10)
    position = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "pk"]
        constraints = [models.CheckConstraint(
            condition=(models.Q(media__isnull=False, temporary="") |
                       (models.Q(media__isnull=True) & ~models.Q(temporary=""))),
            name="attachment_exactly_one_source")]


class AuditLog(models.Model):
    archive = models.ForeignKey(Archive, on_delete=models.CASCADE)
    actor = models.ForeignKey("accounts.Subject", on_delete=models.PROTECT, related_name="+")
    subject = models.ForeignKey("accounts.Subject", on_delete=models.PROTECT, null=True, related_name="+")
    event = models.CharField(max_length=100)
    entity = models.CharField(max_length=40)
    entity_id = models.PositiveBigIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)


class NotificationQuerySet(models.QuerySet):
    def for_user(self, user):
        # Recheck access on every read, including the badge and direct POSTs.
        return self.filter(
            recipient__subject__user=user, recipient__subject__status="active",
            recipient__status="active", recipient__archive__status="active",
            recipient__archive_id=models.F("request__archive_id"),
        ).filter(
            models.Q(kind="submitted", recipient__role__in=["senior", "junior"]) |
            models.Q(kind__in=["approved", "rejected"], request__author_id=models.F("recipient__subject_id"))
        ).exclude(request__status="withdrawn")


class Notification(models.Model):
    class Kind(models.TextChoices):
        SUBMITTED = "submitted", "Новый запрос"
        APPROVED = "approved", "Запрос одобрен"
        REJECTED = "rejected", "Запрос отклонён"

    recipient = models.ForeignKey(Membership, on_delete=models.CASCADE, related_name="notifications")
    request = models.ForeignKey(ApprovalRequest, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    created_at = models.DateTimeField(default=timezone.now)
    read_at = models.DateTimeField(null=True, blank=True)
    objects = NotificationQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(fields=["recipient", "request", "kind"], name="one_notification_per_event"),
        ]
        indexes = [models.Index(fields=["recipient", "read_at"], name="notification_unread")]

class EditSession(models.Model):
    """Private, temporary undo point for one editing session."""
    object = models.ForeignKey(Object, on_delete=models.CASCADE)
    subject = models.ForeignKey("accounts.Subject", on_delete=models.CASCADE)
    initial = models.JSONField()
    changed = models.JSONField(default=list)
    revision = models.DateTimeField()
    expires = models.DateTimeField(db_index=True)
