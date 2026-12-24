from django.db import migrations


def remove_orphan_counters(apps, schema_editor):
    ArchiveCounter = apps.get_model("archive", "ArchiveCounter")

    ArchiveCounter.objects.filter(archive__isnull=True).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("archive", "0012_alter_object_archive"),
    ]

    operations = [
        migrations.RunPython(
            remove_orphan_counters,
            migrations.RunPython.noop,
        ),
    ]
