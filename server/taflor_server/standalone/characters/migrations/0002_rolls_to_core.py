"""The characters host keeps its rolls in the core's log (``RollRecord``,
SPEC §8.5): every ``CharacterRoll`` row moves there, in its order, then the
model goes. A game's dice log reads the same entries as before."""

from django.db import migrations

BATCH = 500


def to_core(apps, schema_editor):
    CharacterRoll = apps.get_model("taflor_characters", "CharacterRoll")
    RollRecord = apps.get_model("table", "RollRecord")
    rows = CharacterRoll.objects.order_by("pk").values_list(
        "game_id", "user_id", "at", "entry"
    )
    batch = []
    for game_id, user_id, at, entry in rows.iterator(chunk_size=BATCH):
        entry = entry if isinstance(entry, dict) else {}
        actor = entry.get("actor")
        batch.append(
            RollRecord(
                game_id=game_id,
                user_id=user_id,
                actor=actor if isinstance(actor, dict) else None,
                roll_id=str(entry.get("roll_id") or "")[:64],
                at=entry.get("at") if type(entry.get("at")) is int else None,
                entry=entry,
                created_at=at,
            )
        )
        if len(batch) >= BATCH:
            RollRecord.objects.bulk_create(batch)
            batch = []
    if batch:
        RollRecord.objects.bulk_create(batch)


def from_core(apps, schema_editor):
    """Back to ``CharacterRoll``, each row with its time. ``at`` is
    ``auto_now_add``, so ``bulk_create`` stamps it with now: the times are
    written again after each batch."""
    CharacterRoll = apps.get_model("taflor_characters", "CharacterRoll")
    RollRecord = apps.get_model("table", "RollRecord")
    rows = RollRecord.objects.order_by("pk").values_list(
        "game_id", "user_id", "entry", "created_at"
    )
    batch = []
    for game_id, user_id, entry, created_at in rows.iterator(chunk_size=BATCH):
        batch.append(
            (CharacterRoll(game_id=game_id, user_id=user_id, entry=entry), created_at)
        )
        if len(batch) >= BATCH:
            _restore(CharacterRoll, batch)
            batch = []
    if batch:
        _restore(CharacterRoll, batch)
    RollRecord.objects.all().delete()


def _restore(CharacterRoll, batch):
    rolls = CharacterRoll.objects.bulk_create([roll for roll, _ in batch])
    for roll, (_, created_at) in zip(rolls, batch, strict=True):
        roll.at = created_at
    CharacterRoll.objects.bulk_update(rolls, ["at"])


class Migration(migrations.Migration):

    dependencies = [
        ("taflor_characters", "0001_characters"),
        ("table", "0008_roll_records"),
    ]

    operations = [
        migrations.RunPython(to_core, from_core),
        migrations.DeleteModel(name="CharacterRoll"),
    ]
