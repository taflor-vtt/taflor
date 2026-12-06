"""Games from before the standalone host have no members. Until then the
default host let superusers in as GM, and nobody else: they keep that role as
members, so no table of such a game is locked out."""

from django.conf import settings
from django.db import migrations


def superusers_lead_games_without_members(apps, schema_editor):
    Game = apps.get_model("table", "Game")
    Membership = apps.get_model("taflor_standalone", "Membership")
    User = apps.get_model(*settings.AUTH_USER_MODEL.split("."))
    admins = list(User.objects.filter(is_superuser=True).values_list("pk", flat=True))
    games = list(
        Game.objects.filter(memberships__isnull=True).values_list("pk", flat=True)
    )
    Membership.objects.bulk_create(
        Membership(game_id=game, user_id=admin, role="gm")
        for game in games
        for admin in admins
    )


class Migration(migrations.Migration):
    dependencies = [
        ("taflor_standalone", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(
            superusers_lead_games_without_members, migrations.RunPython.noop
        ),
    ]
