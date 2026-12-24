from django.db import migrations, models
import django.db.models.deletion


def prepare(apps, schema_editor):
    Archive = apps.get_model("archive", "Archive")
    Object = apps.get_model("archive", "Object")
    Counter = apps.get_model("archive", "ArchiveCounter")
    Transcript = apps.get_model("archive", "Transcript")
    Membership = apps.get_model("archive", "Membership")
    Media = apps.get_model("archive", "Media")
    Artifact = apps.get_model("archive", "Artifact")
    if Object.objects.filter(archive=None).exists() or Media.objects.filter(object=None).exists():
        raise RuntimeError("Назначьте архив старым объектам и объект каждому медиа перед миграцией 0014.")
    for t in Transcript.objects.all():
        ids = set(t.related_objects.values_list("archive_id", flat=True))
        if len(ids) != 1:
            raise RuntimeError(f"Свяжите стенограмму {t.pk} с объектами ровно одного архива.")
        t.archive_id = ids.pop()
        t.save(update_fields=["archive"])
    for a in Archive.objects.all():
        counter, _ = Counter.objects.get_or_create(archive=a)
        for obj in Object.objects.filter(archive=a):
            suffix = (obj.personal_number or "").removeprefix("RLL-")
            if suffix.isdecimal():
                counter.last_number = max(counter.last_number, int(suffix))
            for model in (Media, Artifact):
                for number in model.objects.filter(object=obj).values_list("personal_number", flat=True):
                    tail = number.rsplit("-", 1)[-1]
                    key = tail[0] if tail[:1] in ("F", "A", "V") else ""
                    n = tail[len(key):]
                    if n.isdecimal():
                        obj.sequences[key] = max(obj.sequences.get(key, 0), int(n))
            obj.save(update_fields=["sequences"])
        counter.save()
        if not Membership.objects.filter(archive=a).exists():
            Membership.objects.create(archive=a, subject_id=a.created_by_id, role="senior")


class Migration(migrations.Migration):
    dependencies = [("archive", "0013_remove_orphan_counters")]
    operations = [
        migrations.RenameField("transcript", "objects", "related_objects"),
        migrations.AddField("transcript", "archive", models.ForeignKey(
            "archive.Archive", null=True, on_delete=django.db.models.deletion.PROTECT,
            verbose_name="Архив")),
        migrations.AddField("object", "sequences", models.JSONField(default=dict, editable=False)),
        migrations.RunPython(prepare, migrations.RunPython.noop),
    ]
