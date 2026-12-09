"""The bundled plugin props-basic's candle and lamp as 3D objects (UX-2).

props-basic builds the two meshes on the client, but the picker lists only ``TableProp`` rows,
and nothing made rows for them: a new instance's *Objects* drawer stayed empty. This adds one
active row per mesh where no prop builds it yet, so an instance that made its own keeps those,
and a removed one stays removed after this migration."""

from django.db import migrations

BUILTIN = (
    {
        "identifier": "candle",
        "names": {"en": "Candle", "de": "Kerze"},
        "procedural": "props-basic:candle",
        "size": 0.12,
        "light_color": "#ffb35c",
        "light_radius": 3.0,
        "light_flicker": True,
        "ordering": 0,
    },
    {
        "identifier": "table-lamp",
        "names": {"en": "Table lamp", "de": "Tischlampe"},
        "procedural": "props-basic:lamp",
        "size": 0.35,
        "light_color": "#e9f1ff",
        "light_radius": 6.0,
        "light_flicker": False,
        "ordering": 1,
    },
)


def add_builtin_props(apps, schema_editor):
    TableProp = apps.get_model("table", "TableProp")
    for prop in BUILTIN:
        if TableProp.objects.filter(procedural=prop["procedural"]).exists():
            continue
        if TableProp.objects.filter(identifier=prop["identifier"]).exists():
            continue
        TableProp.objects.create(light_intensity=1.0, is_active=True, **prop)


class Migration(migrations.Migration):
    dependencies = [("table", "0015_game_cover_played")]

    operations = [migrations.RunPython(add_builtin_props, migrations.RunPython.noop)]
