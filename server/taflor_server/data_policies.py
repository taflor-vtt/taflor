"""The data-key policy registry (SPEC §5.3): who may write each key of
``TableObject.data`` and who sees it.

Every key a client writes needs a policy. They come from three places, and
for one key of one object the first that covers it wins:

1. the host's token source providers (``TokenSourceProvider.policies``, e.g.
   a character's ``health``), cached per table by ``shaping``;
2. server extensions enabled for the table's game (``registry.data_policies``, §9.3), for
   their kinds and for keys they add to other kinds;
3. the core's own keys (``CORE_POLICIES``).

Keys under ``data.ext.<plugin>`` are the plugin's namespace. Its manifest's
``dataPolicies`` (§7.3) cover them, a key without one is ``controller``/``all``
(``ext_rules``, ``visible_ext``). Any other key without a policy is refused
(``protocol.apply_data_policies``).

The core's keys are written by the GM and by whoever controls the object
(``controller``), and every member sees them. For measures, notes, paths
and dice the table's player permissions guard most of them
(``player-permission:<kind>.<property>``, the switches of
``taflor_server.permissions``), which ``permissions.check_create`` and
``check_update`` enforce. A marker's colour is the creator's, set by the
server. The core's policies hide nothing from players, so shaping objects
for players needs only the host's and the extensions' (``for_shaping``).
"""

from dataclasses import dataclass, field

from taflor_server.host import WHEN_FIELDS, DataKeyPolicy, policies_for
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

_CORE_NAMES = frozenset((policy.kind, policy.key) for policy in CORE_POLICIES)


def core_names():
    """The ``(kind, key)`` pairs the core has policies for: an extension can't take them."""
    return _CORE_NAMES


def registered(enabled=None):
    """The server extensions' policies, of those in ``enabled`` (ids; all with None)."""
    from taflor_server import registry

    return registry.data_policies.policies(enabled)


def for_writes(provider_policies, enabled):
    """Every policy that decides a write, in the order of precedence: the
    providers', the extensions' in ``enabled`` (ids, ``Shaper.extensions``),
    the core's."""
    return (*provider_policies, *registered(enabled), *CORE_POLICIES)


def for_shaping(provider_policies, enabled):
    """The policies that can hide a key from players: the providers' and those
    of the extensions in ``enabled``. The core's hide nothing
    (``test_data_policies`` checks it)."""
    extensions = registered(enabled)
    if not extensions:
        return provider_policies
    return [*provider_policies, *extensions]


# -- the plugins' own keys: data.ext.<plugin id> (§5.3, §7.3) ------------------


@dataclass(frozen=True)
class ExtRules:
    """The rules of ``data.ext`` in one game: ``loaded`` the ids whose parts players may see
    at all, ``policies`` the ``dataPolicies`` of each loaded plugin that declares some."""

    loaded: frozenset = frozenset()
    policies: dict = field(default_factory=dict)

    def covering(self, plugin_id, kind, source):
        """``{key: DataKeyPolicy}`` for ``plugin_id``'s part of an object. A ``hidden_by``
        switch without an entry of its own is the GM's: only they write and see it."""
        found = policies_for(self.policies.get(plugin_id, ()), kind, source)
        for policy in list(found.values()):
            switch = policy.hidden_by
            if switch is not None and switch not in found:
                found[switch] = DataKeyPolicy(kind, switch, "gm", "gm")
        return found


def ext_rules(lock, own=()):
    """The ``ExtRules`` of a game with the plugin lock ``lock``. ``own``: ids that are no
    plugin's but may keep data there as well (the host's, the enabled server extensions')."""
    policies = {
        plugin_id: manifest_policies(manifest)
        for plugin_id, manifest in lock.manifests()
        if manifest.get("dataPolicies")
    }
    return ExtRules(frozenset((*lock.ids(), *own)), policies)


def manifest_policies(manifest):
    """A manifest's ``dataPolicies`` as ``DataKeyPolicy``s. The install refuses a ``when`` this
    server can't read. A plugin installed before it did may have one, and nobody knows then
    which entry its author meant for an object: the key is hidden from players, and only the
    GM writes it (only the server, when one of its entries says so)."""
    entries = manifest.get("dataPolicies") or ()
    unread = {
        (entry["kind"], entry["key"])
        for entry in entries
        if not set(entry.get("when") or ()) <= set(WHEN_FIELDS)
    }
    servers = {
        (entry["kind"], entry["key"])
        for entry in entries
        if entry.get("writable_by") == "server"
    }
    return (
        *(
            DataKeyPolicy(*name, "server" if name in servers else "gm", "gm")
            for name in sorted(unread)
        ),
        *(
            DataKeyPolicy(**entry)
            for entry in entries
            if (entry["kind"], entry["key"]) not in unread
        ),
    )


def hidden_from_players(policy, part):
    """Whether ``policy`` keeps its key of the plugin's ``part`` from players. Any stored
    value of the switch but false and null counts as on."""
    if policy.visible_to == "gm":
        return True
    if policy.hidden_by is None:
        return False
    switch = part.get(policy.hidden_by)
    return switch is not None and switch is not False


def hides(policies):
    """Whether any of ``policies`` may keep something from players."""
    return any(
        policy.visible_to == "gm" or policy.hidden_by is not None
        for policy in policies.values()
    )


def visible_ext(kind, source, ext, rules):
    """``data.ext`` of an object as players get it: without the parts of plugins the game
    doesn't load, and without the keys a plugin's policies keep for the GM. A part with
    nothing left is left out, so it looks like none. A part that is no object has no keys to
    tell apart: it is left out while a policy may hide something."""
    if not isinstance(ext, dict):
        return {}
    shown = {}
    for plugin_id, part in ext.items():
        if plugin_id not in rules.loaded:
            continue
        policies = rules.covering(plugin_id, kind, source)
        if not isinstance(part, dict):
            if not hides(policies):
                shown[plugin_id] = part
            continue
        kept = {
            key: value
            for key, value in part.items()
            if key not in policies or not hidden_from_players(policies[key], part)
        }
        if kept or not part:
            shown[plugin_id] = kept
    return shown
