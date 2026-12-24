from django.db import migrations


def seed(apps, schema_editor):
    Subject = apps.get_model("accounts", "Subject")
    Counter = apps.get_model("accounts", "SubjectCounter")
    for prefix in ("M", "W"):
        numbers = Subject.objects.filter(personal_number__startswith=prefix + "-")
        tails = (s[2:] for s in numbers.values_list("personal_number", flat=True))
        Counter.objects.create(prefix=prefix, last_number=max(
            (int(t) for t in tails if t.isdecimal()), default=0))


class Migration(migrations.Migration):
    dependencies = [("accounts", "0003_subjectcounter_subject_avatar_subject_user_and_more")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
