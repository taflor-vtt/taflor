"""Turned objects that reach into unexplored fog go into it (MF-2, SPEC §6.7).

``fog.FogMaps.box_fogged`` and migration 0010 took the corners of an object's box in the
wrong order for its outline: corner, corner along one side, the opposite corner. For an
object turned by anything but a multiple of 90° the samples it covers were then found only
in part, so one whose unexplored part lay in the missed area kept showing players what the
fog hides. Both now take the corners in order around the box.

The server works the flag out again whenever something in an area changes, but an object
that nothing touches keeps the old flag. This migration runs 0010 once more with the fixed
outline: the fixed rule only finds more fog, so it only sets ``fogged`` and never clears it,
and it leaves out what 0010 leaves out. The reverse does nothing.
"""

import importlib

from django.db import migrations

long_objects = importlib.import_module("taflor_server.migrations.0010_fog_long_objects")


class Migration(migrations.Migration):
    dependencies = [
        ("table", "0012_object_unfit_db_default"),
    ]

    operations = [
        migrations.RunPython(
            long_objects.fog_long_objects, migrations.RunPython.noop, elidable=True
        ),
    ]
