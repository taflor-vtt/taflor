"""What the host adds to objects, cached so that hot paths never ask it (P-7).

An object's wire shape (protocol v3, SPEC §6.5) needs three things from the
host: the record of its source (``owner``, the token picture), the host's
``meta`` (``TableHost.extend_object``) and the data-key policies of the
table's providers. A note's and GM info's shape also needs the host's
version of its text (``TableHost.note_text``), for a host that has one. The server extensions enabled for the table's game add to
``meta`` and to the policies (``registry.object_shape``,
``registry.data_policies``, §9.3), and their ``meta`` is cached with the
host's. Moves, previews and cursors must not call the host
(§5.8), so these live in the cache (shared between processes with Redis):

- records per table and source reference,
- ``meta`` per object, for the GM and for players,
- the host's note text per object and role, with the digest of the text it
  was made from,
- the policies per table.

The rules of ``data.ext`` (the ``dataPolicies`` of the game's plugins) aren't cached:
``Shaper.ext_rules`` reads the game's lock from the database, and only for objects that have
``data.ext``.

They are forgotten when the host says something changed: ``api.sync_source``,
``api.source_removed`` and ``api.object_changed`` (which hosts call), and when
an object is deleted. Otherwise they expire after the setting
``TABLE_SOURCE_CACHE_SECONDS`` (``cache_seconds``, default 300).

Two host calls remain possible on a hot path, both rare and bounded:

- the first shape or control check after a record's cache entry expired
  asks ``resolve`` once (then it is cached again);
- a player previewing a token they neither control nor own makes
  ``controls`` ask the host (a normal client never does; the consumer
  keeps the answer for ``PREVIEW_CACHE_SECONDS``).

``Shaper(table)`` reads them for one table; ``shape``, ``owner_user_ids`` and
``controls`` are what the rest of the core uses.
"""

import hashlib
import json

from django.core.cache import cache
from django.core.exceptions import ImproperlyConfigured
from django.db.models import Q

from taflor_server import bundled, conf, data_policies, registry
from taflor_server.host import SourceRef, get_host
from taflor_server.models import Game, PluginRecord, RemovedPluginVersion


def cache_seconds():
    """How long a cached record, meta or policy list lives without a change
    (``TABLE_SOURCE_CACHE_SECONDS``)."""
    return conf.setting("TABLE_SOURCE_CACHE_SECONDS")


#: A cached "the provider doesn't know this source".
_MISSING = "missing"


def _ref_digest(ref):
    text = json.dumps(ref.as_dict(), sort_keys=True)
    return hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()


def record_key(table_id, ref):
    return f"taflor:record:{table_id}:{_ref_digest(ref)}"


def meta_key(object_id, for_gm):
    """The cache key of an object's meta for the GM or for players: one each,
    so a shape asks the host only for its own role."""
    # v2: the whole meta, the extensions' parts with the host's (1.0.0). Before, the
    # host's part alone, which a process of this version must not read as the whole.
    return f"taflor:meta:v2:{object_id}:{'gm' if for_gm else 'players'}"


def meta_keys(object_id):
    """Both cache keys of an object's meta."""
    return [meta_key(object_id, True), meta_key(object_id, False)]


def note_text_key(object_id, for_gm):
    """The cache key of the host's text of a note or GM info, for one role."""
    return f"taflor:note-text:{object_id}:{'gm' if for_gm else 'players'}"


def _text_digest(text):
    return hashlib.sha1(text.encode(), usedforsecurity=False).hexdigest()


def host_has_note_text(host):
    """Whether ``host`` changes note texts: a host that leaves ``note_text`` to
    ``DefaultHost`` is never asked, and nothing is cached for it."""
    from taflor_server.host import DefaultHost

    method = getattr(type(host), "note_text", None)
    return method is not None and method is not DefaultHost.note_text


def policies_key(table_id):
    return f"taflor:policies:{table_id}"


def forget_source(table_ids, ref):
    """Forget the record of ``ref`` at the tables ``table_ids``."""
    cache.delete_many([record_key(table_id, ref) for table_id in set(table_ids)])


def forget_object(obj):
    """Forget ``obj``'s meta, its host note texts and the record of its source."""
    keys = [
        *meta_keys(obj.pk),
        note_text_key(obj.pk, True),
        note_text_key(obj.pk, False),
    ]
    if obj.source:
        keys.append(record_key(obj.table_id, obj.source_ref))
    cache.delete_many(keys)


def forget_table(table):
    """Forget the policies of ``table`` (its providers changed)."""
    cache.delete(policies_key(table.pk))


class Shaper:
    """The host's additions for the objects of one table, from the cache."""

    def __init__(self, table, host=None):
        self.table = table
        self._host = host
        self._records = {}
        self._policies = None
        self._extensions = None
        self._ext_rules = None
        self._plugin_ids = None

    @property
    def host(self):
        if self._host is None:
            self._host = get_host()
        return self._host

    def policies(self):
        if self._policies is None:
            key = policies_key(self.table.pk)
            policies = cache.get(key)
            if policies is None:
                policies = list(self.host.policies(self.table))
                cache.set(key, policies, cache_seconds())
            self._policies = policies
        return self._policies

    def extensions(self):
        """The ids of the server extensions enabled for the table's game
        (``extensions.enabled_ids``): with the current lock when it is the
        game's, else with the game's lock, resolved once."""
        if self._extensions is None:
            from taflor_server import extensions

            self._extensions = extensions.enabled_for_table(self.table)
        return self._extensions

    def write_policies(self):
        """Every policy that decides a write (``data_policies.for_writes``)."""
        enabled = self.extensions() if registry.data_policies else ()
        return data_policies.for_writes(self.policies(), enabled)

    def shaping_policies(self):
        """The policies that can hide data keys from players: the host's and
        the server extensions' (``data_policies.for_shaping``)."""
        if not registry.data_policies:
            return self.policies()
        return data_policies.for_shaping(self.policies(), self.extensions())

    def ext_rules(self):
        """The rules of ``data.ext`` in the table's game (``data_policies.ext_rules``), read
        once per ``Shaper``.

        From the game's lock as the database has it now, never from the current one: that is
        the lock a socket loaded when it connected, and a player who connected before an
        update would make the server send the players what the update hides from them."""
        if self._ext_rules is None:
            from taflor_server import extensions, locks

            lock = locks.resolve(Game.objects.get(pk=self.table.game_id))
            own = (getattr(self.host, "id", "host"), *extensions.enabled_ids(lock))
            self._ext_rules = data_policies.ext_rules(lock, own, self._is_plugin)
        return self._ext_rules

    def _is_plugin(self, plugin_id):
        """Whether ``plugin_id`` is or was a plugin of the instance or the table's game: bundled,
        installed (switched on or not) or removed, since a removed plugin's data may have stayed
        (``RemovedPluginVersion``). Asked only for a part under the host's or an extension's
        id: one query for all of these ids."""
        if self._plugin_ids is None:
            own = self._ext_rules.own
            here = Q(game=None) | Q(game=self.table.game_id)
            installed, removed = (
                model.objects.filter(here, plugin_id__in=own).values_list(
                    "plugin_id", flat=True
                )
                for model in (PluginRecord, RemovedPluginVersion)
            )
            # Without the models' orderings, which a union can't use.
            known = installed.union(removed).order_by()
            self._plugin_ids = {*bundled.plugin_ids(), *known}
        return plugin_id in self._plugin_ids

    def record(self, item):
        """The ``SourceRecord`` of an object's source, of a ``source`` dict
        or of a ``SourceRef``; None without a source or when the provider
        doesn't know it."""
        if isinstance(item, SourceRef):
            ref = item
        else:
            source = item if isinstance(item, dict) or item is None else item.source
            if not source:
                return None
            ref = SourceRef.from_dict(source)
        if ref in self._records:
            return self._records[ref]
        key = record_key(self.table.pk, ref)
        record = cache.get(key)
        if record is None:
            try:
                record = self.host.resolve(self.table, ref)
            except LookupError:
                record = _MISSING
            cache.set(key, record, cache_seconds())
        record = None if record == _MISSING else record
        self._records[ref] = record
        return record

    def meta(self, obj, for_gm):
        """``{host id: …, extension id: …}`` for ``obj``'s shape, or None. The
        host and the extensions are asked for the role being shaped only, and
        each role's answer is cached on its own (``meta_key``). A host's id
        that is an extension's too keeps the host's part."""
        key = meta_key(obj.pk, for_gm)
        cached = cache.get(key)
        if cached is None or cached[0] != obj.source:
            meta = {}
            if registry.object_shape:
                meta.update(registry.object_shape.meta(obj, for_gm, self.extensions()))
            extra = self.host.extend_object(obj, for_gm)
            if extra:
                meta[getattr(self.host, "id", "host")] = extra
            cached = (obj.source, meta)
            cache.set(key, cached, cache_seconds())
        return cached[1] or None

    def note_text(self, obj, for_gm):
        """The text ``obj``'s ``html`` is rendered from: the host's version
        of ``data.text`` (``TableHost.note_text``), or None for the text as it
        is (not a note, no text, or a host without ``note_text``). Cached per
        object and role with the digest of the text it was made from."""
        if obj.kind not in (obj.KIND_NOTE, obj.KIND_GMINFO):
            return None
        text = obj.data.get("text") if isinstance(obj.data, dict) else None
        if not isinstance(text, str) or not text.strip():
            return None
        if not host_has_note_text(self.host):
            return None
        key = note_text_key(obj.pk, for_gm)
        digest = _text_digest(text)
        cached = cache.get(key)
        if cached is not None and cached[0] == digest:
            return cached[1]
        result = self.host.note_text(self.table, obj, text, for_gm)
        if not isinstance(result, str):
            raise ImproperlyConfigured(
                f"TableHost.note_text must return a str, not {type(result).__name__}."
            )
        cache.set(key, (digest, result), cache_seconds())
        return result

    def owner_user_ids(self, item):
        """The owners of an object's source (or of a ``source`` dict)."""
        record = self.record(item)
        return tuple(record.owner_user_ids) if record is not None else ()

    def is_owned(self, item):
        """Whether an object (or a ``source`` dict) belongs to users through
        its source (a player's token): such tokens reveal fog and are never
        fogged."""
        return bool(self.owner_user_ids(item))

    def reveals_fog(self, item):
        """Whether an object (or a ``source`` dict) reveals fog through its
        source: it is owned and its record doesn't say otherwise
        (``SourceRecord.reveals_fog``)."""
        record = self.record(item)
        return record is not None and bool(record.owner_user_ids) and record.reveals_fog

    def shape(self, obj, for_gm, controllers=None):
        """``obj``'s wire shape for the GM (``for_gm``) or a player.
        ``controllers``: its ``controller_ids()``, if the caller has them."""
        record = self.record(obj)
        return obj.as_dict(
            for_gm,
            policies=self.shaping_policies(),
            owner=record.owner() if record is not None else None,
            meta=self.meta(obj, for_gm),
            url=record.image_url if record is not None else None,
            controllers=controllers,
            note_text=self.note_text(obj, for_gm),
            ext_rules=(
                self.ext_rules()
                if not for_gm
                and isinstance(obj.data, dict)
                and obj.data.get(data_policies.EXT)
                else None
            ),
        )


def shape(obj, for_gm, shaper=None):
    return (shaper or Shaper(obj.table)).shape(obj, for_gm)


def controls(obj, user, shaper=None):
    """Whether ``user`` controls ``obj``: one of ``controlled_by`` or an owner
    of its source (the core rule), else what the host's ``controls`` says.

    The host is asked only when the core rule says no, so ordinary moves by
    a token's controller never reach it (P-7); a host can grant control
    this way, not take it.
    """
    if user is None or not user.is_authenticated:
        return False
    if obj.is_controlled_by(user):
        return True
    shaper = shaper or Shaper(obj.table)
    if user.pk in shaper.owner_user_ids(obj):
        return True
    return bool(shaper.host.controls(obj, user))
