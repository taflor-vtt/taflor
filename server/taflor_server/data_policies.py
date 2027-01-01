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
(``ext_rules``, ``visible_ext``, ``written_ext``). Any other key without a policy is refused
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

from collections.abc import Callable
from dataclasses import dataclass, field

from taflor_server.host import (
    PLAYER_PERMISSION,
    WHEN_FIELDS,
    DataKeyPolicy,
    policies_for,
)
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
    """The rules of ``data.ext`` in one game: ``loaded`` the plugins of its lock, ``policies``
    the ``dataPolicies`` of each of them that declares some, ``own`` the ids that may keep data
    there without being a plugin (the host's, the enabled server extensions')."""

    loaded: frozenset = frozenset()
    policies: dict = field(default_factory=dict)
    own: frozenset = frozenset()
    #: Whether an id of ``own`` is also a plugin's: bundled, installed for the game or removed.
    is_plugin: Callable[[str], bool] = lambda plugin_id: False

    def loads(self, plugin_id):
        """Whether players may see the part of ``plugin_id`` at all. An id of ``own`` that a
        plugin has too counts only while the lock has the plugin: the part may be the plugin's,
        and its policies are gone with it."""
        if plugin_id in self.loaded:
            return True
        return plugin_id in self.own and not self.is_plugin(plugin_id)

    def covering(self, plugin_id, kind, source):
        """``{key: DataKeyPolicy}`` for ``plugin_id``'s part of an object. A ``hidden_by``
        switch without an entry of its own is the GM's: only they write and see it."""
        found = policies_for(self.policies.get(plugin_id, ()), kind, source)
        for policy in list(found.values()):
            switch = policy.hidden_by
            if switch is not None and switch not in found:
                found[switch] = DataKeyPolicy(kind, switch, "gm", "gm")
        return found


def ext_rules(lock, own, is_plugin):
    """The ``ExtRules`` of a game with the plugin lock ``lock``. ``own`` and ``is_plugin`` as
    there."""
    policies = {
        plugin_id: manifest_policies(manifest)
        for plugin_id, manifest in lock.manifests()
        if manifest.get("dataPolicies")
    }
    return ExtRules(frozenset(lock.ids()), policies, frozenset(own), is_plugin)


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


def newly_shown(old_manifest, new_manifest):
    """``["<kind>: <key>"]``: the keys the old version of a plugin keeps from players and the
    new one may show them, for the warning before an update or a rollback. It compares the
    entries of each key, so a rewritten ``when`` is named too, even if it covers the same
    objects."""
    old, new = _visibility(old_manifest), _visibility(new_manifest)
    shown = []
    for (kind, key), rules in sorted(old.items()):
        after = new.get((kind, key), [])
        if not any(visible_to == "gm" or switch for visible_to, switch, _ in rules):
            continue
        # The same entries first: what follows covers only what nothing covered before.
        if after[: len(rules)] == rules:
            continue
        # Hidden from players in every case.
        always = next((i for i, rule in enumerate(after) if not rule[2]), None)
        if always is not None and all(
            visible_to == "gm" for visible_to, _, _ in after[: always + 1]
        ):
            continue
        shown.append(f"{kind}: {key}")
    return shown


def _visibility(manifest):
    """``{(kind, key): [(visible_to, hidden_by, when)]}`` of a manifest, in the order the
    server applies them, switches without an entry included (``ExtRules.covering``)."""
    policies = manifest_policies(manifest)
    found = {}
    for policy in policies:
        found.setdefault((policy.kind, policy.key), []).append(
            (policy.visible_to, policy.hidden_by, dict(policy.when or {}))
        )
    for policy in policies:
        if policy.hidden_by is not None:
            rules = found.setdefault((policy.kind, policy.hidden_by), [])
            rule = ("gm", None, dict(policy.when or {}))
            if rule not in rules:
                rules.append(rule)
    return found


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
        if not rules.loads(plugin_id):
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


def written_ext(kind, source, stored, patch, rules, *, is_gm, allowed):
    """The ``data.ext`` of ``patch`` as it may be written over ``stored`` (the object's
    ``ext``, {} for a new one): every stored part, with those ``patch`` names as they are
    afterwards, and None for one that goes.

    A part replaces the stored one, but a key its writer may not write keeps its stored value
    without an error: one for the server (nobody's here), one for the GM from a player, one
    under a player permission that is off (``allowed(switch)``), and for a player also what
    they don't get (``visible_ext``), which they couldn't send back. None removes the keys
    its writer may write, and the part once nothing is left.

    ProtocolError for a switch of ``hidden_by`` that isn't true or false, unless it is the
    stored value sent back."""
    written = dict(stored)
    for plugin_id, part in patch.items():
        if not is_gm and not rules.loads(plugin_id):
            continue
        old = stored.get(plugin_id)
        policies = rules.covering(plugin_id, kind, source)
        if not isinstance(part, dict | None):
            # The stored value sent back (``protocol.check_ext_parts``).
            continue
        if old is not None and not isinstance(old, dict):
            if is_gm or not hides(policies):
                written[plugin_id] = part
            continue
        old = old or {}

        def writable(key, policies=policies, old=old):
            policy = policies.get(key)
            if policy is None:
                return True
            if policy.writable_by == "server":
                return False
            if is_gm:
                return True
            if policy.writable_by.startswith(PLAYER_PERMISSION):
                if not allowed(policy.writable_by.removeprefix(PLAYER_PERMISSION)):
                    return False
            elif policy.writable_by == "gm":
                return False
            return not hidden_from_players(policy, old)

        new = {key: value for key, value in (part or {}).items() if writable(key)}
        _check_switches(policies, new, old)
        # In the stored order, so a write that changes nothing stores nothing new.
        result = {
            key: new.pop(key, value) if writable(key) else value
            for key, value in old.items()
            if key in new or not writable(key)
        }
        result.update(new)
        if result or part == {}:
            written[plugin_id] = result
        elif plugin_id in stored:
            written[plugin_id] = None if part is None else {}
    return written


def _check_switches(policies, part, stored):
    from django.utils.translation import gettext as _

    from taflor_server.protocol import ProtocolError

    switches = {policy.hidden_by for policy in policies.values()}
    for key, value in part.items():
        if key not in switches or isinstance(value, bool):
            continue
        # With its type: in Python 1 is True.
        if key not in stored or (type(value), value) != (
            type(stored[key]),
            stored[key],
        ):
            raise ProtocolError(_("%(field)s must be true or false") % {"field": key})
