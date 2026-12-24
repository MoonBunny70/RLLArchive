from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class UpgradeTest(TransactionTestCase):
    def test_existing_archive(self):
        executor = MigrationExecutor(connection)
        target = executor.loader.graph.leaf_nodes()
        previous = [("accounts", "0002_alter_subject_options"), ("archive", "0013_remove_orphan_counters")]
        executor.migrate(previous)
        old = executor.loader.project_state(previous).apps
        person = old.get_model("accounts", "Subject").objects.create(
            personal_number="M-057", gender="M", birth_date="1999-02-01")
        archive = old.get_model("archive", "Archive").objects.create(title="Старый", created_by=person)
        obj = old.get_model("archive", "Object").objects.create(
            archive=archive, author=person, personal_number="RLL-041", status="registered")
        transcript = old.get_model("archive", "Transcript").objects.create(name="Запись")
        old.get_model("archive", "Transcript")._meta.get_field("objects").remote_field.through.objects.create(
            transcript_id=transcript.pk, object_id=obj.pk)
        MigrationExecutor(connection).migrate(target)
        from accounts.models import Subject
        from archive.models import Archive, Transcript
        self.assertEqual(Subject.objects.create(gender="M").personal_number, "M-058")
        self.assertEqual(Archive.objects.get(pk=archive.pk).counter.last_number, 41)
        self.assertEqual(Transcript.objects.get(pk=transcript.pk).related_objects.get().pk, obj.pk)
