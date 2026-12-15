"""Where a game's management screens are (SPEC §11.1).

A host mounts them under the game's own address with ``manage.games.urls``, as the standalone
host does at ``g/<game>/manage/``. A host that doesn't keeps them where ``manage.urls`` has them,
at ``games/g/<game>/`` under its management path. ``screen_url`` finds them in either place.
"""

from django.urls import NoReverseMatch, reverse

#: The namespace of ``manage.games.urls``.
NAMESPACE = "manage_game"
#: Each screen's name in ``manage.urls``.
IN_MANAGE = {
    "index": "manage:game",
    "plugin": "manage:game_plugin",
    "skin": "manage:game_skin",
    "remove": "manage:game_remove",
    "archive": "manage:game_archive",
    "export": "manage:game_export",
    "system": "manage:game_system",
    "dice": "manage:game_dice",
    "documents": "manage:game_documents",
    "document_access": "manage:game_document_access",
}


def screen_url(game, name="index", *args):
    """The path of the screen ``name`` (a key of ``IN_MANAGE``) of ``game`` (a ``Game`` or its
    key), with the further ``args`` of its URL. ``NoReverseMatch`` where the host mounts it
    nowhere."""
    key = getattr(game, "key", game)
    try:
        return reverse(f"{NAMESPACE}:{name}", args=[key, *args])
    except NoReverseMatch:
        return reverse(IN_MANAGE[name], args=[key, *args])
