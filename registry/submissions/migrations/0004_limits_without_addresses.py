# The limits no longer key on the client's address (submissions.limits): a submission keeps a
# hash of its mailbox, a failed login the hash of the name or the browser tried. The old
# failures, keyed by address, are of no use and go.

from django.db import migrations, models


def drop_failures(apps, schema_editor):
    apps.get_model("submissions", "LoginFailure").objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ("submissions", "0003_pending"),
    ]

    operations = [
        migrations.RemoveField(model_name="submission", name="client"),
        migrations.AddField(
            model_name="submission",
            name="sender",
            field=models.CharField(blank=True, db_index=True, max_length=64),
        ),
        migrations.RunPython(drop_failures, migrations.RunPython.noop),
        migrations.RemoveField(model_name="loginfailure", name="client"),
        migrations.AddField(
            model_name="loginfailure",
            name="scope",
            field=models.CharField(
                choices=[("name", "name"), ("device", "device")], default="name", max_length=8
            ),
        ),
        migrations.AddField(
            model_name="loginfailure",
            name="key",
            field=models.CharField(db_index=True, default="", max_length=64),
            preserve_default=False,
        ),
    ]
