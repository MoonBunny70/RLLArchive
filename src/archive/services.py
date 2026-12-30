from django.db import transaction
from django.utils import timezone

from .models import (
    Archive,
    Object,
    ArchiveCounter,
    Membership,
)


# Создание Архива с прилегающим Счетчиком и ролью создателя
@transaction.atomic
def create_archive(*, title, description, created_by, discoverable=False):
    archive = Archive.objects.create(
        title=title, discoverable=discoverable,
        description=description,
        created_by=created_by,
    )

    initialize_archive(archive)
    return archive


def initialize_archive(archive):
    ArchiveCounter.objects.create(archive=archive)

    Membership.objects.create(
        archive=archive,
        subject=archive.created_by,
        role=Membership.Role.SENIOR,
        status=Membership.Status.ACTIVE,
    )


def occupied_numbers(archive):
    """Вызывать после блокировки счётчика архива."""
    numbers = archive.archive_objects.exclude(status=Object.Status.ARCHIVED).values_list(
        "personal_number", flat=True
    )
    return {int(n[4:]) for n in numbers if n and n.startswith("RLL-") and n[4:].isdecimal()}


# Регистрация с приобретением номера
@transaction.atomic
def register_object(object_id):
    obj = Object.objects.select_for_update().get(pk=object_id)

    if obj.status != Object.Status.DRAFT:
        raise ValueError("Зарегистрировать можно только Черновик!")

    if obj.archive.status != Archive.Status.ACTIVE:
        raise ValueError("Архив закрыт.")
    if not obj.title.strip() or not obj.description.strip():
        raise ValueError("Заполните название и описание.")
    if obj.participants.count() < 2:
        raise ValueError("Нужны минимум два участника события.")
    if not obj.transcripts.filter(archive=obj.archive).exists():
        raise ValueError("Добавьте стенограмму из этого архива.")
    if not hasattr(obj, "visualization"):
        raise ValueError("Добавьте визуализацию.")
    if not obj.visualization.text.strip():
        notes = list(obj.visualization.selected_artifacts().values_list("visual_note", flat=True))
        if not notes or not all(note.strip() for note in notes):
            raise ValueError("Заполните общий текст или пояснения ко всем выбранным артефактам.")
    for media in obj.visualization.media.all():
        if media.object_id != obj.pk or not media.artifacts.filter(object=obj).exists():
            raise ValueError("Для каждого медиа визуализации нужен артефакт этого объекта.")

    counter = (
        ArchiveCounter.objects
        .select_for_update()
        .get(archive=obj.archive)
    )

    used = occupied_numbers(obj.archive)
    next_number = 1
    while next_number in used:
        next_number += 1
    personal_number = f"RLL-{next_number:03d}"
    # Older versions kept the unique number on soft-deleted objects.
    Object.objects.filter(archive=obj.archive, status=Object.Status.ARCHIVED,
                          personal_number=personal_number).update(personal_number=None)

    obj.personal_number = personal_number
    obj.status = Object.Status.REGISTERED
    obj.registered_at = timezone.now()
    for items in (obj.media_files, obj.artifacts):
        for item in items.filter(personal_number__startswith="DRAFT-"):
            number = personal_number + item.personal_number[5:]
            items.filter(pk=item.pk).update(personal_number=number)

    obj.save(
        update_fields=[
            "personal_number",
            "status",
            "registered_at",
            "updated_at",
            ]
    )

    counter.last_number = max(next_number, max(used, default=0))
    counter.save(update_fields=["last_number"])

    return obj
