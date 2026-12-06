"""The data-key policy registry (SPEC §5.3): who may write each key of
``TableObject.data`` and who sees it.

Every key a client writes needs a policy. They come from three places, and
for one key of one object the first that covers it wins:

1. the host's token source providers (``TokenSourceProvider.policies``, e.g.
   a character's ``health``), cached per table by ``shaping``;
2. server extensions (``register``, the ``data_policies`` registry of §9.3);
3. the core's own keys (``CORE_POLICIES``).

Keys under ``data.ext.<plugin>`` are the plugin's namespace: they need no
policy of their own here (the plugin's manifest declares them, §7.3; until
manifests are read, ``controller``/``all``). Any other key without a policy
is refused (``protocol.apply_data_policies``).

The core's keys are written by the GM and by whoever controls the object
(``controller``), and every member sees them. For measures, notes, paths
and dice the table's player permissions guard most of them
(``player-permission:<kind>.<property>``, the switches of
``taflor_server.permissions``), which ``permissions.check_create`` and
``check_update`` enforce. A marker's colour is the creator's, set by the
server. The core's policies hide nothing from players, so shaping objects
for players needs only the host's and the extensions' (``for_shaping``).
"""

from taflor_server.host import DataKeyPolicy
from taflor_server.models import TableObject

#: The namespace of plugins' own keys: ``data.ext.<plugin id>`` (§5.3).
EXT = "ext"


def _keys(kind, keys, writable_by="controller"):
    return tuple(DataKeyPolicy(kind, key, writable_by) for key in keys)


def _guarded(kind, properties):
    """Keys guarded by a player permission switch ``<kind>.<property>``."""
    return tuple(
        DataKeyPolicy(kind, key, f"player-permission:{kind}.{prop}")
        for prop, keys in properties.items()
        for key in keys
    )


_IMAGE_KEYS = ("grid", "fog", "effect", "imageFrame")
_MEDIA_KEYS = ("playback", "label", "title")

#: The core kinds' keys (§5.2, §5.3), as the server validates and the client
#: writes them.
CORE_POLICIES = (
    *_keys(TableObject.KIND_IMAGE, _IMAGE_KEYS),
    *_keys(TableObject.KIND_MAP, _IMAGE_KEYS),
    *_keys(TableObject.KIND_TOKEN, ("shape", "frame", "border")),
    *_keys(TableObject.KIND_AUDIO, _MEDIA_KEYS),
    *_keys(TableObject.KIND_VIDEO, _MEDIA_KEYS),
    *_keys(TableObject.KIND_PROP, ("prop", "light")),
    *_guarded(
        TableObject.KIND_MEASURE,
        {"shape": ("shape", "angle"), "color": ("color",)},
    ),
    *_guarded(
        TableObject.KIND_NOTE,
        {
            "text": ("text",),
            "style": ("style",),
            "font": ("font",),
            "size": ("size",),
            "color": ("color", "ink"),
            "align": ("align",),
        },
    ),
    *_guarded(
        TableObject.KIND_PATH,
        {
            "shape": ("nodes", "closed"),
            "style": ("style",),
            "color": ("color",),
            "width": ("width",),
            "spacing": ("spacing",),
            "opacity": ("opacity",),
            "markers": ("start", "end"),
            "label": ("label", "label_side"),
            "motion": ("motion", "motion_speed"),
        },
    ),
    *_keys(TableObject.KIND_MARKER, ("group", "style", "navigation")),
    *_keys(TableObject.KIND_MARKER, ("color", "color_user_id"), "server"),
    *_keys(TableObject.KIND_GMINFO, ("text", "icon", "section"), "gm"),
    *_guarded(TableObject.KIND_DIE, {"value": ("value",), "skin": ("skin",)}),
    # The sides: chosen when a die is created, then the GM's alone
    # (``permissions.check_update``).
    *_keys(TableObject.KIND_DIE, ("sides",)),
)

_registered = []


def register(*policies):
    """Add a server extension's policies (``DataKeyPolicy``) for its kinds or
    for keys it adds to core kinds; they win over the core's."""
    for policy in policies:
        if not isinstance(policy, DataKeyPolicy):
            raise TypeError(f"not a DataKeyPolicy: {policy!r}")
        if policy.key == EXT:
            raise ValueError("data.ext belongs to the plugins (§5.3)")
    _registered.extend(policies)


def registered():
    """The server extensions' policies."""
    return tuple(_registered)


def for_writes(provider_policies):
    """Every policy that decides a write, in the order of precedence: the
    providers', the extensions', the core's."""
    return (*provider_policies, *_registered, *CORE_POLICIES)


def for_shaping(provider_policies):
    """The policies that can hide a key from players: the providers' and the
    extensions'. The core's hide nothing (``test_data_policies`` checks it)."""
    if not _registered:
        return provider_policies
    return [*provider_policies, *_registered]
