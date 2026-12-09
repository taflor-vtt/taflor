"""Role labels capitalised, as in the rest of the UI. Labels only, no data change."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("taflor_standalone", "0004_external_identities"),
    ]

    operations = [
        migrations.AlterField(
            model_name="invite",
            name="role",
            field=models.CharField(
                choices=[("player", "Player"), ("viewer", "Viewer")],
                default="player",
                max_length=8,
                verbose_name="role",
            ),
        ),
        migrations.AlterField(
            model_name="membership",
            name="role",
            field=models.CharField(
                choices=[
                    ("gm", "Game master"),
                    ("player", "Player"),
                    ("viewer", "Viewer"),
                ],
                default="player",
                max_length=8,
                verbose_name="role",
            ),
        ),
    ]
