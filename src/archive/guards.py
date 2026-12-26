from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from django.db.models.signals import m2m_changed, pre_delete
from django.dispatch import receiver

from .models import Artifact, Media, Object, Transcript, Visualization


@receiver(m2m_changed, sender=Object.related_objects.through)
def check_links(sender, instance, action, pk_set, **kwargs):
    if action == "pre_add" and (instance.pk in pk_set or
            Object.objects.filter(pk__in=pk_set).exclude(archive_id=instance.archive_id).exists()):
        raise ValidationError("Связи возможны только между разными объектами одного архива.")


@receiver(m2m_changed, sender=Visualization.artifacts.through)
@receiver(m2m_changed, sender=Visualization.references.through)
def check_depictions(sender, instance, action, reverse, model, pk_set, **kwargs):
    if action != "pre_add":
        return
    for target in model.objects.filter(pk__in=pk_set):
        visual, item = (target, instance) if reverse else (instance, target)
        if isinstance(item, Artifact):
            if item.object_id != visual.object_id or item.media_id:
                raise ValidationError("Выберите предмет этого объекта.")
        elif not visual.object.related_objects.filter(pk=item.pk, archive_id=visual.object.archive_id,
                                                      status="registered").exists():
            raise ValidationError("Выберите связанное досье этого архива.")


@receiver(m2m_changed, sender=Visualization.media.through)
def check_media(sender, instance, action, reverse, model, pk_set, **kwargs):
    if action != "pre_add":
        return
    for target in model.objects.filter(pk__in=pk_set):
        visual, media = (target, instance) if reverse else (instance, target)
        if media.object_id != visual.object_id or not media.artifacts.filter(object_id=visual.object_id).exists():
            raise ValidationError("Медиа должно быть артефактом этого объекта.")


@receiver(m2m_changed, sender=Transcript.related_objects.through)
@receiver(m2m_changed, sender=Object.participants.through)
def check_required_links(sender, instance, action, model, pk_set, **kwargs):
    transcript = sender == Transcript.related_objects.through
    if action == "pre_add" and transcript:
        if model.objects.filter(pk__in=pk_set).exclude(archive_id=instance.archive_id).exists():
            raise ValidationError("Стенограмма принадлежит другому архиву.")
    if action not in ("pre_remove", "pre_clear"):
        return
    relation = "transcripts" if transcript else "participants"
    required = 1 if transcript else 2
    if isinstance(instance, Object):
        objects = Object.objects.filter(pk=instance.pk)
        removed = pk_set
    else:
        objects = Object.objects.filter(**{relation: instance})
        if pk_set is not None:
            objects = objects.filter(pk__in=pk_set)
        removed = {instance.pk}
    for obj in objects.exclude(status=Object.Status.DRAFT):
        if removed is None or getattr(obj, relation).exclude(pk__in=removed).count() < required:
            raise ValidationError("Нельзя нарушить комплектность зарегистрированного объекта.")


@receiver(pre_delete, sender=Visualization)
@receiver(pre_delete, sender=Transcript)
@receiver(pre_delete, sender=Artifact)
@receiver(pre_delete, sender=Media)
def protect_links(sender, instance, **kwargs):
    if sender is Visualization:
        protected = Object.objects.filter(pk=instance.object_id).exclude(status=Object.Status.DRAFT).exists()
    elif sender is Transcript:
        protected = any(o.transcripts.count() <= 1 for o in instance.related_objects.exclude(status="draft"))
    elif sender is Artifact:
        protected = (instance.media_id and instance.media.visualizations.exists()) or (
            instance.object.status != "draft" and instance.depictions.filter(text="").exists()
        )
    else:
        protected = instance.visualizations.exists()
    if protected:
        raise ProtectedError("Запись нужна для сохранения связей объекта.", [instance])
