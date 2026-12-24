from django.db import transaction

from .models import (
    Archive,
    Object,
    ArchiveCounter,
    Membership,
)


# Создание Архива с прилегающим Счетчиком и ролью создателя
@transaction.atomic
def create_archive(*, title, description, created_by):
    archive = Archive.objects.create(
        title=title,
        description=description,
        created_by=created_by,
    )

    ArchiveCounter.objects.create(
        archive=archive,
        lust_number=0,
    )

    Membership.objects.create(
        archive=archive,
        subject=created_by,
        role=Membership.Role.SENIOR,
        status=Membership.Status.ACTIVE,
    )

    return archive


# Регистрация с приобретением номера
@transaction.atomic
def register_object(object_id):
    obj = Object.objects.select_for_update().get(pk=object_id)

    if obj.status != Object.Status.DRAFT:
        raise ValueError("Зарегистрировать можно только Черновик!")

    # Повторная блокировка, если создали/получили Объект без блокировки
    counter = (
        ArchiveCounter.objects
        .select_for_update()
        .get(archive=obj.archive)
    )

    next_number = counter.last_number + 1
    personal_number = f"RLL-{next_number:03d}"

    # Номер не занят
    if Object.objects.filter(
        archive=obj.archive,
        personal_number=personal_number,
    ).exists():
        raise ValueError(
            f"Номер {personal_number} уже используется "
            f"в архиве «{obj.archive.title}»."
            "Проверьте счетчик архива. "
        )

    obj.personal_number = personal_number
    obj.status = Object.Status.REGISTERED

    obj.save(
        update_fields=[
            "personal_number",
            "status",
            "updated_at"
            ]
    )

    counter.last_number = next_number
    counter.save(update_fields=["last_number"])

    return obj
