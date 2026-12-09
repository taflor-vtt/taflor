"""The audit log's rows name a game account as people know it (SPEC §4.1, §11.1, UX-2).

Rows written before ``TableHost.display_name`` kept the synthesized user name
``ga+<game pk>+<username>``. A row whose actor is still a game account gets the account's
username and its game's name, as new rows do (``standalone.host.instance_name``). A row whose account is
gone takes the username from the synthesized name, with its game's name while the game exists,
else with the game's number: "Cleo (game 12)". That stays unique and can't pass for an instance
account, so no two actors merge and the game's pk isn't lost."""

import re

from django.db import migrations

SYNTHESIZED = re.compile(r"^ga\+(\d+)\+(.+)$")
BATCH = 1000


def readable_names(apps, schema_editor):
    AuditEntry = apps.get_model("table", "AuditEntry")
    GameAccount = apps.get_model("taflor_standalone", "GameAccount")
    Game = apps.get_model("table", "Game")
    games = dict(Game.objects.values_list("pk", "name"))
    accounts = {
        user_id: (username, game_id)
        for user_id, username, game_id in GameAccount.objects.values_list(
            "user_id", "username", "game_id"
        )
    }
    rows = AuditEntry.objects.filter(actor_name__startswith="ga+").only(
        "pk", "actor_id", "actor_name"
    )
    changed = []
    for entry in rows.iterator(chunk_size=BATCH):
        if entry.actor_id is not None:
            if entry.actor_id not in accounts:
                # An instance account an admin gave such a name: it is its real name.
                continue
            username, game_id = accounts[entry.actor_id]
        else:
            match = SYNTHESIZED.match(entry.actor_name)
            if match is None:
                continue
            game_id, username = int(match[1]), match[2]
        game = games.get(game_id)
        name = f"{username} ({game})" if game else f"{username} (game {game_id})"
        entry.actor_name = name[:150]
        changed.append(entry)
        if len(changed) >= BATCH:
            AuditEntry.objects.bulk_update(changed, ["actor_name"])
            changed = []
    if changed:
        AuditEntry.objects.bulk_update(changed, ["actor_name"])


class Migration(migrations.Migration):
    dependencies = [
        ("taflor_standalone", "0005_role_labels"),
        ("table", "0015_game_cover_played"),
    ]

    operations = [migrations.RunPython(readable_names, migrations.RunPython.noop)]
