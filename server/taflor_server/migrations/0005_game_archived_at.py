"""When a game was archived (``Game.archived_at``, ``api.archive_game``)."""

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("table", "0004_plugin_records_and_audit"),
    ]

    operations = [
        migrations.AddField(
            model_name="game",
            name="archived_at",
            field=models.DateTimeField(
                blank=True, null=True, verbose_name="archived at"
            ),
        ),
    ]
