"""The document store (SPEC §5.5): ``Document``, ``DocumentAccess`` and
``DocumentMigration``. Additive: no existing row changes."""

import django.core.validators
import django.db.models.deletion
import django.utils.timezone
import taflor_server.models
import uuid
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("table", "0006_game_archived_at"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Document",
            fields=[
                (
                    "created_at",
                    models.DateTimeField(auto_now_add=True, verbose_name="created at"),
                ),
                (
                    "modified_at",
                    models.DateTimeField(auto_now=True, verbose_name="modified at"),
                ),
                (
                    "id",
                    models.UUIDField(
                        default=uuid.uuid4,
                        editable=False,
                        primary_key=True,
                        serialize=False,
                    ),
                ),
                (
                    "system",
                    models.CharField(
                        max_length=32,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[a-z0-9][a-z0-9-]{1,31}$"
                            )
                        ],
                        verbose_name="system",
                    ),
                ),
                ("type", models.SlugField(max_length=64, verbose_name="type")),
                (
                    "subtype",
                    models.SlugField(blank=True, max_length=64, verbose_name="subtype"),
                ),
                (
                    "schema_version",
                    models.PositiveIntegerField(verbose_name="schema version"),
                ),
                ("name", models.CharField(max_length=200, verbose_name="name")),
                ("data", models.JSONField(default=dict, verbose_name="data")),
                (
                    "image",
                    models.FileField(
                        blank=True,
                        max_length=256,
                        upload_to=taflor_server.models.document_image_path,
                        verbose_name="picture",
                    ),
                ),
                (
                    "default_access",
                    models.PositiveSmallIntegerField(
                        choices=[
                            (0, "none"),
                            (1, "limited"),
                            (2, "observer"),
                            (3, "owner"),
                        ],
                        default=0,
                        verbose_name="default access",
                    ),
                ),
                (
                    "revision",
                    models.PositiveIntegerField(default=1, verbose_name="revision"),
                ),
                ("size", models.PositiveIntegerField(default=0, verbose_name="size")),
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
                    "owner",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="owner",
                    ),
                ),
                (
                    "parent",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="children",
                        to="table.document",
                        verbose_name="parent",
                    ),
                ),
            ],
            options={
                "verbose_name": "document",
                "verbose_name_plural": "documents",
            },
        ),
        migrations.CreateModel(
            name="DocumentAccess",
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
                    "level",
                    models.PositiveSmallIntegerField(
                        choices=[
                            (0, "none"),
                            (1, "limited"),
                            (2, "observer"),
                            (3, "owner"),
                        ],
                        verbose_name="level",
                    ),
                ),
                (
                    "document",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="access",
                        to="table.document",
                        verbose_name="document",
                    ),
                ),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="+",
                        to=settings.AUTH_USER_MODEL,
                        verbose_name="user",
                    ),
                ),
            ],
            options={
                "verbose_name": "document access",
                "verbose_name_plural": "document access",
            },
        ),
        migrations.CreateModel(
            name="DocumentMigration",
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
                    "system",
                    models.CharField(
                        max_length=32,
                        validators=[
                            django.core.validators.RegexValidator(
                                "^[a-z0-9][a-z0-9-]{1,31}$"
                            )
                        ],
                        verbose_name="system",
                    ),
                ),
                (
                    "from_version",
                    models.CharField(max_length=64, verbose_name="from version"),
                ),
                (
                    "to_version",
                    models.CharField(max_length=64, verbose_name="to version"),
                ),
                (
                    "documents",
                    models.PositiveIntegerField(default=0, verbose_name="documents"),
                ),
                (
                    "ran_at",
                    models.DateTimeField(
                        default=django.utils.timezone.now, verbose_name="ran at"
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
            ],
            options={
                "verbose_name": "document migration",
                "verbose_name_plural": "document migrations",
                "ordering": ("-ran_at", "-pk"),
            },
        ),
        migrations.AddIndex(
            model_name="document",
            index=models.Index(
                fields=["game", "system", "type", "subtype"],
                name="taflor_doc_game_type",
            ),
        ),
        migrations.AddIndex(
            model_name="document",
            index=models.Index(fields=["game", "owner"], name="taflor_doc_game_owner"),
        ),
        migrations.AddConstraint(
            model_name="document",
            constraint=models.CheckConstraint(
                condition=models.Q(("default_access__lte", 3)),
                name="taflor_doc_default_access",
            ),
        ),
        migrations.AddConstraint(
            model_name="documentaccess",
            constraint=models.UniqueConstraint(
                fields=("document", "user"), name="taflor_doc_access_once"
            ),
        ),
        migrations.AddConstraint(
            model_name="documentaccess",
            constraint=models.CheckConstraint(
                condition=models.Q(("level__gte", 1), ("level__lte", 3)),
                name="taflor_doc_access_level",
            ),
        ),
        migrations.AddIndex(
            model_name="documentmigration",
            index=models.Index(
                fields=["game", "system"], name="taflor_doc_migration_game"
            ),
        ),
    ]
