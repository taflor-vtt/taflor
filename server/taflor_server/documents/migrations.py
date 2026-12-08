"""A game's system and plugins across the changes of its plugin lock (SPEC §5.5, §8.1).

``locks`` calls ``check_lock_change`` for every change of a game's lock (an enable, a disable,
an update, a rollback, a pin, the update of all games), inside its transaction, with the
game's row locked and before it writes. It refuses with ``locks.LockRefused``, which rolls
everything back, and otherwise migrates the game's documents:

- The game's system (``Game.system``) can't be switched off while it is the game's system.
  Only a plugin of kind ``system`` counts: any other id is a host system (``phasesix``, or a
  ``client`` plugin of that id), and nothing here reads it or refuses for it.
- A system that ``extends`` another is checked when it is enabled: the target is installed (or
  bundled) at a version its range takes. Nothing is merged in 1.0 (Q10).
- When the version of a plugin in the lock changes (or it comes back on), the game's
  documents of it must fit the new version (Q11): every ``(type, subtype)`` the game has
  documents of is declared, at a ``schemaVersion`` no lower than the documents'.
  Otherwise the change is refused with the reason. For the game's system these are all
  its documents, for every other plugin its ``plugin-state`` documents, the only ones it
  can have.
- Documents below the new ``schemaVersion`` are migrated with the plugin's own steps: read under ``select_for_update``,
  every step from their version up applied in memory, each result checked against the new
  schema and the size limit, and written with new revisions only when all of them pass. One
  failing document refuses the whole change, the pins and every document as they were.
  The changed documents go out after the commit as any write does (``store.notify``), and
  the run is recorded (``DocumentMigration``).

- The game's table objects of every plugin whose version changes are checked against the
  new version's object kinds (``kind_recheck``): those that fail are marked ``unfit`` and
  kept, so this never refuses a change for an object, only for the work's size.

A ``doc.update`` that races it waits for the game's row: it lands before (and is migrated
with the rest) or after, with a stale ``base`` (``doc.conflict``). A create takes the same
lock before it resolves the version, so nothing is stored at the old version afterwards.

A run inside a request stops at ``REQUEST_WORK``, shared by every plugin a change
migrates and the objects it checks: the CLI runs the larger ones (``unbounded``).

The steps (manifest ``migrations``, declarative only, OD-6) work on a document's data, with
JSON Pointers below it. A step whose place is missing does nothing, except ``default``:

- ``rename {path, name}``: the key at ``path`` gets the name ``name`` in the same object;
- ``move {from, path}``: the value at ``from`` moves to ``path``, replacing what is there;
- ``delete {path}``: the value at ``path`` goes;
- ``default {path, value}``: ``value`` is set at ``path`` where nothing is yet;
- ``map {path, values: [{from, to}]}``: the value at ``path`` becomes the ``to`` of the first
  pair whose ``from`` equals it.

``move`` and ``default`` create the objects on the way to ``path``. A step that would have to
go through a value that is no object (or an index outside a list) fails, and with it the
change.
"""

import contextlib
import contextvars
import time

from django.db import connection
from django.db.models import Count, Q, Sum
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from taflor_server import bundled, kind_recheck
from taflor_server.documents import errors, patch, schemas, store
from taflor_server.documents.limits import limits
from taflor_server.models import Document, DocumentMigration, PluginRecord

#: The codes of the refusals here (``locks.LockRefused``).
SYSTEM = "system"
MIGRATION = "migration"
EXTENDS = "extends"

#: What a run inside a request may do while it holds the game's row, in units of about a
#: microsecond on a small server: about 3 seconds. Each document costs
#: ``DOCUMENT_WORK``, each ``BYTES_PER_WORK`` bytes of it one more, each migration step
#: applied to it ``STEP_WORK`` (5.8 µs measured), and its validation the steps it takes
#: (``plugin_kinds.CHECK_BUDGET``). 5,000 small documents with a few steps fit, 50 MiB
#: or thousands of steps each don't: the operator's CLI runs those (``unbounded``).
REQUEST_WORK = 2_500_000
DOCUMENT_WORK = 300
BYTES_PER_WORK = 8
STEP_WORK = 6
_MISSING = object()


class StepFailed(Exception):
    """A step that can't be applied to a document's data."""


def _plugins(lock):
    """``(id, kind, version, manifest)`` of the plugins of ``lock``."""
    if lock.members is None:
        return [
            (plugin.id, plugin.kind, plugin.version, plugin.manifest)
            for plugin in bundled.plugins()
        ]
    return [
        (member.id, member.kind, member.version, member.manifest)
        for member in lock.members
    ]


def system_plugin(lock, system):
    """``(version, manifest)`` of the plugin of kind ``system`` with the id ``system`` in
    ``lock``, or None: a host system, or none."""
    if not system:
        return None
    for plugin_id, kind, version, manifest in _plugins(lock):
        if plugin_id == system and kind == schemas.SYSTEM_KIND:
            return version, manifest
    return None


def check_lock_change(game, old, new, plugin_id, *, disabling):
    """Check the change of ``game``'s lock from ``old`` to ``new`` (``locks.Lock``) for its
    system and migrate its documents (see the module). ``game`` is its locked row.
    ``LockRefused`` when the change can't be made."""
    from taflor_server.locks import LockRefused

    before = system_plugin(old, game.system)
    after = system_plugin(new, game.system)
    if disabling and plugin_id == game.system and before is not None and after is None:
        raise LockRefused(
            SYSTEM,
            _(
                "%(id)s is this game's system and stays on while it is. Choose another "
                "system for the game first."
            )
            % {"id": plugin_id},
        )
    if not disabling and plugin_id is not None:
        _check_extends(game, new, plugin_id)
    was = {pid: version for pid, _kind, version, _manifest in _plugins(old)}
    changed = sorted(
        (pid, kind, version, manifest)
        for pid, kind, version, manifest in _plugins(new)
        if was.get(pid) != version
    )
    if not changed:
        return
    with shared_budget():
        for pid, kind, version, manifest in changed:
            everything = pid == game.system and kind == schemas.SYSTEM_KIND
            migrate(
                game,
                new,
                pid,
                was.get(pid, ""),
                (version, manifest),
                types=None if everything else (schemas.PLUGIN_STATE,),
            )
        # The stored objects of its kinds, checked against the new version (§7.7).
        for pid, _kind, version, _manifest in changed:
            kind_recheck.recheck(game, new, pid, version)


def _check_extends(game, lock, plugin_id):
    from taflor_server.installs import semver
    from taflor_server.locks import LockRefused

    found = next(
        (
            (kind, manifest)
            for pid, kind, _version, manifest in _plugins(lock)
            if pid == plugin_id
        ),
        None,
    )
    if found is None or found[0] != schemas.SYSTEM_KIND:
        return
    extends = found[1].get("extends")
    if not isinstance(extends, dict):
        return
    target, wanted = extends.get("id"), extends.get("version")
    versions = [
        plugin.version for plugin in bundled.plugins() if plugin.id == target
    ] + list(
        PluginRecord.objects.filter(plugin_id=target, bundled=False)
        .filter(Q(game=None) | Q(game=game.pk))
        .values_list("version", flat=True)
    )

    def meets(version):
        try:
            return semver.satisfies(version, wanted)
        except ValueError:
            return False

    if not any(meets(version) for version in versions):
        raise LockRefused(
            EXTENDS,
            _(
                "%(id)s extends %(target)s %(range)s, which isn't installed at such a "
                "version."
            )
            % {"id": plugin_id, "target": target, "range": wanted},
        )


class _Budget:
    """The work a run may still do (``left``, None: no limit), in ``REQUEST_WORK``'s
    units."""

    def __init__(self, left):
        self.left = left

    def charge(self, work):
        """Spend ``work``. Whether it was there."""
        if self.left is None:
            return True
        self.left -= work
        return self.left >= 0


_budget = contextvars.ContextVar("migration_budget", default=None)


@contextlib.contextmanager
def shared_budget():
    """One ``REQUEST_WORK`` for every lock change inside, such as the games of
    ``update_all_games``. Inside another budget, that one stays."""
    if _budget.get() is not None:
        yield
        return
    token = _budget.set(_Budget(REQUEST_WORK))
    try:
        yield
    finally:
        _budget.reset(token)


@contextlib.contextmanager
def unbounded():
    """No limit to the runs inside: the operator's CLI, which no request timeout cuts
    off."""
    token = _budget.set(_Budget(None))
    try:
        yield
    finally:
        _budget.reset(token)


def current_budget():
    """The budget of the run this is part of, or a fresh ``REQUEST_WORK`` outside any
    (``kind_recheck`` shares it)."""
    return _budget.get() or _Budget(REQUEST_WORK)


def budget_spent():
    """Whether the run's budget is used up: a refusal then means "too much here", not a
    document that doesn't migrate."""
    budget = _budget.get()
    return budget is not None and budget.left is not None and budget.left < 0


def _too_much(game, system, version, count):
    from taflor_server.locks import LockRefused

    return LockRefused(
        MIGRATION,
        ngettext(
            "Migrating %(count)s document of %(system)s takes longer than a page may "
            "hold the game. Run it on the server: taflor plugin update %(system)s "
            "--version %(version)s --game %(game)s",
            "Migrating %(count)s documents of %(system)s takes longer than a page may "
            "hold the game. Run it on the server: taflor plugin update %(system)s "
            "--version %(version)s --game %(game)s",
            count,
        )
        % {"count": count, "system": system, "version": version, "game": game.key},
    )


def _targets(levels, manifest, system, version):
    """``{(type, subtype): schemaVersion}`` of the new version for the ``levels`` the game
    has documents at. ``LockRefused`` for a missing type or a lower version (Q11)."""
    from taflor_server.locks import LockRefused

    types = manifest.get("types") if isinstance(manifest.get("types"), dict) else {}
    targets = {}
    for type_, subtype, have, _count, _size in levels:
        declared = types.get(type_)
        declared = declared.get(subtype) if isinstance(declared, dict) else None
        declared = declared.get("schemaVersion") if isinstance(declared, dict) else None
        names = {
            "system": system,
            "version": version,
            "type": type_,
            "subtype": subtype,
        }
        if not isinstance(declared, int) or isinstance(declared, bool):
            raise LockRefused(
                MIGRATION,
                _(
                    "%(system)s %(version)s declares no documents of the type "
                    "%(type)s/%(subtype)s, which this game has."
                )
                % names,
            )
        if declared < have:
            raise LockRefused(
                MIGRATION,
                _(
                    "%(system)s %(version)s has %(type)s/%(subtype)s at schema version "
                    "%(declared)s, older than the %(have)s of this game's documents."
                )
                % {**names, "declared": declared, "have": have},
            )
        targets[(type_, subtype)] = declared
    return targets


def migrate(game, lock, system, from_version, after, *, types=None):
    """Migrate ``game``'s documents of the plugin ``system`` to its version ``after``
    (``(version, manifest)``) of ``lock``: all of them, or those of the ``types`` given.
    Returns the number of documents changed, and records the run when there were any.
    ``LockRefused`` with the reason otherwise.

    The game's row is locked for the whole run, so a run in a request stops at
    ``REQUEST_WORK`` (see ``_Budget``): before it reads anything, by the documents' count
    and bytes, and while it validates, by the steps taken. The CLI runs it ``unbounded``.
    """
    from taflor_server.locks import LockRefused

    to_version, manifest = after
    started = time.monotonic()
    # Every write of a document of the game waits for the game's row, which is ours: what
    # these counts say stays true until the commit.
    mine = Document.objects.filter(game=game, system=system)
    if types is not None:
        mine = mine.filter(type__in=types)
    levels = list(
        mine.values_list("type", "subtype", "schema_version")
        .annotate(count=Count("pk"), size=Sum("size"))
        .order_by()
    )
    targets = _targets(levels, manifest, system, to_version)
    lagging = [level for level in levels if level[2] < targets[level[:2]]]
    if not lagging:
        return 0
    count = sum(level[3] for level in lagging)
    steps = _steps(manifest)
    # Each document goes through every step from its version up: known before reading.
    applied = sum(
        level_count
        * sum(
            len(steps.get((type_, subtype, version), ()))
            for version in range(have + 1, targets[(type_, subtype)] + 1)
        )
        for type_, subtype, have, level_count, _size in lagging
    )
    budget = _budget.get() or _Budget(REQUEST_WORK)
    if not budget.charge(
        count * DOCUMENT_WORK
        + sum(level[4] for level in lagging) // BYTES_PER_WORK
        + applied * STEP_WORK
    ):
        raise _too_much(game, system, to_version, count)
    which = Q()
    for type_, subtype, have, _count, _size in lagging:
        which |= Q(type=type_, subtype=subtype, schema_version=have)
    documents = list(mine.select_for_update().filter(which).order_by("pk"))
    bounds = limits()
    changed, entries = [], {}
    for document in documents:
        key = (document.type, document.subtype)
        target = targets[key]
        try:
            entry = entries.get(key) or entries.setdefault(
                key, schemas.entry(game, lock, system, document.type, document.subtype)
            )
            data = patch._clone(document.data)
            for version in range(document.schema_version + 1, target + 1):
                found = steps.get((document.type, document.subtype, version))
                if found is None:
                    raise StepFailed(
                        _("there is no migration to schema version %(version)s")
                        % {"version": version}
                    )
                for step in found:
                    data = apply_step(data, step)
            check = schemas.CHECK_BUDGET
            if budget.left is not None:
                check = min(check, max(budget.left, 0))
            spent = []
            try:
                schemas.validate(
                    entry, data, bounds["max_depth"], budget=check, spent=spent
                )
            except errors.DocumentError as error:
                if (
                    error.code == errors.PAYLOAD_TOO_LARGE
                    and check < schemas.CHECK_BUDGET
                    and spent
                    and spent[0] >= check
                ):
                    raise _too_much(game, system, to_version, count) from None
                raise
            budget.charge(spent[0])
            size = store.size_of(document.name, data)
            if size > bounds["max_bytes"]:
                raise StepFailed(
                    _("it would be larger than %(size)s KB")
                    % {"size": bounds["max_bytes"] // 1024}
                )
        except (StepFailed, errors.DocumentError) as error:
            raise LockRefused(
                MIGRATION,
                _(
                    "The document %(name)s (%(type)s/%(subtype)s) can't be migrated to "
                    "%(system)s %(version)s: %(reason)s"
                )
                % {
                    "name": document.name,
                    "type": document.type,
                    "subtype": document.subtype,
                    "system": system,
                    "version": to_version,
                    "reason": error,
                },
            ) from None
        changed.append((document, data, size, target, entry))
    now = timezone.now()
    for document, data, size, target, _entry in changed:
        document.data = data
        document.size = size
        document.schema_version = target
        document.revision += 1
        document.modified_at = now
    _write([document for document, *_rest in changed])
    # One batch after the commit: one query for their access and one pass to send them.
    store.notify_many(
        store.Change(store.UPSERTED, document, limited_keys=entry.limited_keys)
        for document, _data, _size, _target, entry in changed
    )
    DocumentMigration.objects.create(
        game=game,
        system=system,
        from_version=from_version,
        to_version=to_version,
        documents=len(changed),
    )
    migrate.last_seconds = time.monotonic() - started
    return len(changed)


migrate.last_seconds = 0.0


def _write(documents):
    """Store the migrated fields of ``documents`` with one statement run for all of them:
    the game's row stays locked while they are written, and a ``save`` per document takes
    seconds at the quota."""
    meta = Document._meta
    fields = [
        meta.get_field(name)
        for name in ("data", "size", "schema_version", "revision", "modified_at")
    ]
    quote = connection.ops.quote_name
    sql = "UPDATE {} SET {} WHERE {} = %s".format(
        quote(meta.db_table),
        ", ".join(f"{quote(field.column)} = %s" for field in fields),
        quote(meta.pk.column),
    )
    rows = [
        [
            *(
                field.get_db_prep_save(getattr(document, field.attname), connection)
                for field in fields
            ),
            meta.pk.get_db_prep_value(document.pk, connection),
        ]
        for document in documents
    ]
    with connection.cursor() as cursor:
        cursor.executemany(sql, rows)


def _steps(manifest):
    """``{(type, subtype, to): [step]}`` of the manifest's ``migrations``."""
    found = {}
    for item in manifest.get("migrations") or ():
        if isinstance(item, dict) and isinstance(item.get("steps"), list):
            found[(item.get("type"), item.get("subtype"), item.get("to"))] = item[
                "steps"
            ]
    return found


# -- the steps ------------------------------------------------------------------------------


def _tokens(pointer):
    try:
        tokens = patch.parse_pointer(pointer)
    except ValueError:
        raise StepFailed(_("%(path)s is no JSON Pointer") % {"path": pointer}) from None
    if not tokens:
        raise StepFailed(_("a step can't change the whole data"))
    return tokens


def _child(container, token):
    if isinstance(container, dict):
        return container.get(token, _MISSING)
    if isinstance(container, list):
        if token.isdigit() and int(token) < len(container):
            return container[int(token)]
        return _MISSING
    return _MISSING


def _get(data, tokens):
    value = data
    for token in tokens:
        value = _child(value, token)
        if value is _MISSING:
            return _MISSING
    return value


def _parent(data, tokens, create):
    """The container of the place ``tokens`` and its last token. With ``create`` the
    objects on the way are made; otherwise None when the way is missing."""
    container = data
    for index, token in enumerate(tokens[:-1]):
        child = _child(container, token)
        if child is _MISSING:
            if not create or not isinstance(container, dict):
                if create:
                    raise StepFailed(
                        _("%(path)s goes through a value that is no object")
                        % {"path": patch.pointer_of(tokens[: index + 1])}
                    )
                return None, tokens[-1]
            child = container[token] = {}
        container = child
    if not isinstance(container, (dict, list)):
        if not create:
            return None, tokens[-1]
        raise StepFailed(
            _("%(path)s goes through a value that is no object")
            % {"path": patch.pointer_of(tokens[:-1])}
        )
    return container, tokens[-1]


def _set(data, tokens, value):
    container, last = _parent(data, tokens, create=True)
    if isinstance(container, dict):
        container[last] = value
    elif last.isdigit() and int(last) < len(container):
        container[int(last)] = value
    else:
        raise StepFailed(
            _("%(path)s is no place in its list") % {"path": patch.pointer_of(tokens)}
        )


def _remove(data, tokens):
    container, last = _parent(data, tokens, create=False)
    if isinstance(container, dict):
        return container.pop(last, _MISSING)
    if isinstance(container, list) and last.isdigit() and int(last) < len(container):
        return container.pop(int(last))
    return _MISSING


def apply_step(data, step):
    """``data`` after the declarative ``step`` (see the module). ``StepFailed`` with the
    reason."""
    if not isinstance(data, dict) or not isinstance(step, dict):
        raise StepFailed(_("the step or the data is no object"))
    op = step.get("op")
    if op == "rename":
        tokens = _tokens(step.get("path"))
        container, last = _parent(data, tokens, create=False)
        if isinstance(container, dict) and last in container:
            name = step.get("name")
            if not isinstance(name, str) or not name:
                raise StepFailed(_("rename needs a name"))
            value = container.pop(last)
            container[name] = value
    elif op == "move":
        source, target = _tokens(step.get("from")), _tokens(step.get("path"))
        if target[: len(source)] == source and target != source:
            raise StepFailed(_("a value can't be moved into itself"))
        value = _remove(data, source)
        if value is not _MISSING:
            _set(data, target, value)
    elif op == "delete":
        _remove(data, _tokens(step.get("path")))
    elif op == "default":
        tokens = _tokens(step.get("path"))
        if _get(data, tokens) is _MISSING:
            _set(data, tokens, patch._clone(step.get("value")))
    elif op == "map":
        tokens = _tokens(step.get("path"))
        value = _get(data, tokens)
        if value is not _MISSING:
            for pair in step.get("values") or ():
                if isinstance(pair, dict) and patch.equal(value, pair.get("from")):
                    _set(data, tokens, patch._clone(pair.get("to")))
                    break
    else:
        raise StepFailed(_("%(op)s is no migration step") % {"op": op})
    return data
