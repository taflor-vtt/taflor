"""The core's roll log (``RollRecord``, SPEC §5.1, §8.5): additive, no data
migration over existing rows."""

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("table", "0006_game_archived_at"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="RollRecord",
            fields=[
                (
                    "id",
                    models.AutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "actor",
                    models.JSONField(blank=True, null=True, verbose_name="actor"),
                ),
                (
                    "roll_id",
                    models.CharField(blank=True, max_length=64, verbose_name="roll id"),
                ),
                (
                    "at",
                    models.BigIntegerField(blank=True, null=True, verbose_name="at"),
                ),
                ("entry", models.JSONField(verbose_name="entry")),
                (
                    "visibility",
                    models.CharField(
                        default="all", max_length=16, verbose_name="visibility"
                    ),
                ),
                (
                    "created_at",
                    models.DateTimeField(
                        default=django.utils.timezone.now, verbose_name="created at"
                    ),
                ),
                (
                    "game",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to="table.game",
                        verbose_name="game",
                    ),
                ),
                (
                    "table",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to="table.table",
                        verbose_name="table",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="user",
                    ),
                ),
            ],
            options={
                "verbose_name": "roll",
                "verbose_name_plural": "rolls",
                "ordering": ("-pk",),
                "indexes": [
                    models.Index(fields=["game", "-id"], name="taflor_roll_game_id")
                ],
            },
        ),
    ]
