from django.db import transaction

from .models import Object, ArchiveCounter


# Регистрация с приобретением номера
@transaction.atomic
def register_object(object_id):
    obj = Object.objects.select_for_update().get(pk=object_id)

    if obj.status != Object.Status.DRAFT:
        raise ValueError("Зарегистрировать можно только Черновик!")

    # Повторная блокировка, если создали/получили Объект без блокировки
    counter = ArchiveCounter.objects.select_for_update().get(
        name="object"
    )

    next_number = counter.last_number + 1
    personal_number = f"RLL-{next_number:03d}"

    # Номер не занят
    if Object.objects.filter(personal_number=personal_number).exists():
        raise ValueError(
            f"Номер {personal_number} уже используется!"
            "Проверьте счетчик архива."
        )

    obj.personal_number = personal_number
    obj.status = Object.Status.REGISTERED

    obj.save(update_fields=["personal_number", "status", "updated_at"])

    counter.last_number = next_number
    counter.save(update_fields=["last_number"])

    return obj
