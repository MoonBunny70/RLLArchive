"""Section-level undo. Caller holds the object lock for every mutation."""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from accounts.models import Subject
from archive.models import Artifact, EditSession, Media, Object, Transcript, Visualization


LIFETIME = timedelta(hours=24)


def discard(field):
    name, storage = field.name, field.storage

    def cleanup():
        if not (Subject.objects.filter(avatar=name).exists() or Media.objects.filter(file=name).exists()
                or Object.objects.filter(photo=name).exists()):
            storage.delete(name)

    if name:
        transaction.on_commit(cleanup, robust=True)


def snapshot(obj):
    visual = Visualization.objects.filter(object=obj).first()
    records = obj.transcripts.filter(archive=obj.archive).values("id", "name", "content", "fixation_date")
    return {
        "media": list(obj.media_files.values("id", "file", "personal_number", "media_type")),
        "artifact": list(obj.artifacts.values("id", "media_id", "personal_number", "artifact_type",
                                             "description", "visual_note")),
        "transcript": [dict(row, fixation_date=row["fixation_date"].isoformat()) for row in records],
        "visual": {
            "text": visual.text,
            "media": list(visual.media.filter(object=obj).values_list("pk", flat=True)),
            "artifacts": list(visual.artifacts.filter(object=obj).values_list("pk", flat=True)),
            "references": list(visual.references.filter(archive=obj.archive).values_list("pk", flat=True)),
        } if visual else None,
    }


@transaction.atomic
def cleanup_expired():
    expired = EditSession.objects.select_for_update().filter(expires__lte=timezone.now()).order_by("expires")[:30]
    count = 0
    for state in expired:
        for name in state.initial.get("retained", []):
            discard(Media(file=name).file)
        state.delete()
        count += 1
    return count


def current(request, obj):
    key = request.session.get(f"editor:{obj.pk}")
    if not key:
        return None
    states = EditSession.objects
    if request.method == "POST":
        states = states.select_for_update()
    return states.filter(pk=key, object=obj, subject=request.person, expires__gt=timezone.now()).first()


def start(request, obj):
    cleanup_expired()
    state = EditSession.objects.create(object=obj, subject=request.person, initial=snapshot(obj),
                                       revision=obj.updated_at, expires=timezone.now() + LIFETIME)
    request.session[f"editor:{obj.pk}"] = state.pk
    return state


def checked(request, obj):
    state = current(request, obj)
    token = request.GET.get("edit")
    if token and (not state or token != str(state.pk)):
        raise ValidationError("Сеанс редактирования завершён. Откройте досье заново.")
    if state and state.revision != obj.updated_at:
        raise ValidationError("Досье изменилось в другом окне. Откройте редактор заново.")
    return state


def record(state, obj, kind=None):
    if not state:
        return
    if kind and kind not in state.changed:
        state.changed.append(kind)
    state.revision = obj.updated_at
    state.expires = timezone.now() + LIFETIME
    fields = ["revision", "changed", "expires"]
    if kind == "media":
        fields.append("initial")
    state.save(update_fields=fields)


def release(field, state):
    if state and any(row["file"] == field.name for row in state.initial["media"]):
        state.initial.setdefault("retained", []).append(field.name)
    else:
        discard(field)


def workspace_url(obj, state, section):
    url = reverse("workspace", args=[obj.pk])
    if state:
        url += f"?edit={state.pk}"
    return f"{url}#{section}"


def restore_attachments(obj, state, kind):
    model = Media if kind == "media" else Artifact
    original = {row["id"]: row for row in state.initial[kind]}
    live = {row.pk: row for row in model.objects.filter(object=obj)}
    for pk, row in live.items():
        if pk not in original:
            if kind == "media":
                discard(row.file)
            elif row.depictions.exists():
                raise ValidationError("Сначала отмените выбор этого артефакта в визуализации.")
            row.delete()

    for pk, data in original.items():
        row = live.get(pk)
        if kind == "media":
            if row and row.file.name == data["file"]:
                continue
            if not Media._meta.get_field("file").storage.exists(data["file"]):
                raise ValidationError("Исходный файл недоступен. Раздел оставлен без изменений.")
            if row:
                discard(row.file)
        elif data["media_id"] and not obj.media_files.filter(pk=data["media_id"]).exists():
            raise ValidationError("Сначала восстановите связанный медиафайл.")
        if row:
            # Notes belong to the visualization, not to an artifact description edit.
            fields = {k: v for k, v in data.items() if k not in ("id", "visual_note")}
            model.objects.filter(object=obj, pk=pk).update(**fields)
        else:
            # Normal save() allocates a new number. Restore the exact original ID and number.
            model.objects.bulk_create([model(object=obj, **data)])


def restore_transcripts(obj, records):
    for data in records:
        pk = data["id"]
        record = Transcript.objects.select_for_update().filter(pk=pk, archive=obj.archive).first()
        fields = {key: data[key] for key in ("name", "content")}
        if not record:
            record = Transcript.objects.create(pk=pk, archive=obj.archive, **fields)
            Transcript.objects.filter(pk=pk).update(fixation_date=parse_datetime(data["fixation_date"]))
        elif record.related_objects.exclude(pk=obj.pk).exists():
            if record.name != data["name"] or record.content != data["content"]:
                raise ValidationError("Общая стенограмма изменилась в другом досье.")
        else:
            Transcript.objects.filter(pk=pk).update(**fields)
        record.related_objects.add(obj)
    for record in obj.transcripts.filter(archive=obj.archive).exclude(pk__in=[r["id"] for r in records]):
        if record.related_objects.exclude(pk=obj.pk).exists():
            record.related_objects.remove(obj)
        else:
            record.delete()


def restore_visual(obj, initial):
    data = initial["visual"]
    if data is None:
        Visualization.objects.filter(object=obj).delete()
    else:
        visual, _ = Visualization.objects.update_or_create(object=obj, defaults={"text": data["text"]})
        for key, allowed in (
            ("artifacts", obj.artifacts.filter(media=None)),
            ("media", obj.media_files.filter(artifacts__object=obj)),
            ("references", obj.related_objects.filter(archive=obj.archive, status="registered")),
        ):
            if allowed.filter(pk__in=data[key]).count() != len(data[key]):
                raise ValidationError("Восстановите исходные артефакты, медиа и связи досье перед откатом.")
            getattr(visual, key).set(data[key])
    notes = {row["id"]: row["visual_note"] for row in initial["artifact"]}
    for item in obj.artifacts.all():
        note = notes.get(item.pk, "")
        if item.visual_note != note:
            obj.artifacts.filter(pk=item.pk).update(visual_note=note)


@transaction.atomic
def restore(obj, state, kind):
    if not state or kind not in state.changed:
        raise Http404
    if kind in ("artifact", "media"):
        restore_attachments(obj, state, kind)
    elif kind == "transcript":
        restore_transcripts(obj, state.initial[kind])
    elif kind == "visual":
        restore_visual(obj, state.initial)
    else:
        raise Http404
    if kind == "media":
        state.initial.pop("retained", None)
        state.save(update_fields=["initial"])
    state.changed.remove(kind)
    obj.save(update_fields=["updated_at"])
    record(state, obj)
