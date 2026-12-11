"""Importing a game archive (SPEC §11.4): a new game from ``<game>.taflor.zip``.

``import_game(path, user)`` reads the archive at ``path`` (``transfer.archive``, which keeps
the path, entry and size rules) and makes a new game of it, led by ``user``. It never
overwrites: the game gets the archive's key, or the key with ``-2``, ``-3``… when that is
taken, and every record a new id.

It checks everything before it writes anything:

1. ``export.json`` and every part against the protocol's ``export/v1/`` schemas, the fields
   against the models (lengths, choices), an object's data against the protocol's bounds
   (``MAX_DATA_BYTES``, ``MAX_DATA_DEPTH``), every id once, a combatant's token on its table,
   a document's parent a top-level document of its system in the same or an earlier part;
2. the plugins: the archive's lock pins what the instance has at that version, another
   installed version where it hasn't, and reports what it lacks (their objects keep their
   data and render as fallbacks). An archive with documents of a plugin the instance hasn't
   installed, or only at versions that don't declare their ``(type, subtype)`` at their
   ``schema_version`` or later, is refused, naming ``id@version``;
3. every table's settings and every object as a create checks them, under the new game's lock
   (``transfer.cleaning``); the write stores what these checks return;
4. every document: the core limits, its plugin's quota in the game, and the schema of its
   type when it is at the installed ``schemaVersion`` (older ones are checked after their
   migration);
5. every media file as an upload (§5.6): an image through ``uploads.prepare_image``, audio and
   video by their first bytes, each at most ``TABLE_MAX_UPLOAD_MB``. The checked files wait
   in a folder of ``export.work_dir``.

Then it writes in one transaction, the files inside ``uploads.remove_files_on_error``, so a
failure leaves neither rows nor files. Owners become the importing user (an embedded
document has its parent's access, as in the store), ``created_by`` too, and a token's source
is kept only for a document of the archive (remapped); other providers' sources are dropped
and the tokens keep their data. Documents below the installed ``schemaVersion`` then run
through the plugin's migrations (``documents.migrations.migrate``), with the caller's budget:
a page's import that would migrate too much is refused and names ``taflor game import``.
"""

import base64
import binascii
import json
import logging
import posixpath
import shutil
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files import File
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from django.utils.translation import gettext as _
from taflor_protocol import validator

from taflor_server import bundled, conf, covers, fog, hooks, locks
from taflor_server.documents import access, errors, migrations, schemas, store
from taflor_server.documents.limits import limits as document_limits
from taflor_server.host import get_host
from taflor_server.installs import catalogues, semver
from taflor_server.models import (
    Combat,
    Combatant,
    Document,
    Game,
    PluginRecord,
    Table,
    TableObject,
)
from taflor_server.protocol import (
    MAX_DATA_BYTES,
    MAX_DATA_DEPTH,
    PROTOCOL_VERSION,
    ProtocolError,
)
from taflor_server.transfer import cleaning, export
from taflor_server.transfer.archive import EXPORT_JSON, Archive, ImportRefused
from taflor_server.uploads import (
    MEDIA_EXTENSIONS,
    UploadError,
    media_matches_type,
    prepare_image,
    remove_files_on_error,
    save_file,
)

logger = logging.getLogger(__name__)

#: The largest ``settings`` of a game or a table, as JSON.
SETTINGS_BYTES = 256 * 1024
#: The provider whose sources an archive keeps (remapped): the core's documents.
DOCS = "docs"
_IMAGE = "image"
_MEDIA_TYPES = {}
for _type, _extension in MEDIA_EXTENSIONS.items():
    _MEDIA_TYPES.setdefault(_extension, _type)


@dataclass
class Report:
    """What an import made and left out."""

    game: Game | None = None
    tables: int = 0
    objects: int = 0
    documents: int = 0
    media: int = 0
    migrated: int = 0
    #: ``id@version`` of the archive's plugins the instance hasn't installed.
    missing: list = field(default_factory=list)
    #: ``(id, archive version, version used)`` where the instance has another version.
    moved: list = field(default_factory=list)
    #: Token sources of providers whose records the archive doesn't hold.
    dropped_sources: int = 0
    #: ``{"id@version": count}`` of objects of a plugin the new game leaves off that don't
    #: fit this instance's newest version of it (``_left_out_lock``). They are kept as they
    #: were, as fallbacks (§5.2), as in the game they came from.
    unfit: dict = field(default_factory=dict)

    def as_dict(self):
        return {
            "game": self.game.key if self.game else None,
            "tables": self.tables,
            "objects": self.objects,
            "documents": self.documents,
            "media": self.media,
            "migrated": self.migrated,
            "missing": self.missing,
            "moved": [list(item) for item in self.moved],
            "dropped_sources": self.dropped_sources,
            "unfit": [[name, count] for name, count in sorted(self.unfit.items())],
        }


def _refuse(message, errors=()):
    raise ImportRefused(message, errors)


def _schema_errors(name, schema, value):
    """The problems of ``value`` against the protocol schema ``schema``, as lines."""
    found = []
    for error in validator(schema).iter_errors(value):
        where = "/".join(str(part) for part in error.absolute_path)
        found.append(f"{name}{'#/' + where if where else ''}: {error.message[:300]}")
        if len(found) >= 20:
            break
    return found


def _check_schema(name, schema, value):
    found = _schema_errors(name, schema, value)
    if found:
        _refuse(
            _("%(name)s doesn't fit the game archive format.") % {"name": name}, found
        )


def _json_size(value):
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode())


def _too_deep(value, limit, depth=0):
    if depth > limit:
        return True
    if isinstance(value, dict):
        return any(_too_deep(item, limit, depth + 1) for item in value.values())
    if isinstance(value, list):
        return any(_too_deep(item, limit, depth + 1) for item in value)
    return False


def _model_problems(instance, exclude, where):
    try:
        instance.clean_fields(exclude=exclude)
    except ValidationError as error:
        return [
            f"{where}: {name} {' '.join(messages)}"
            for name, messages in error.message_dict.items()
        ]
    return []


@dataclass
class _Plan:
    """What the checks found, for the writing pass."""

    meta: dict
    key: str
    name: str
    settings: dict
    lock: object = None
    document_ids: set = field(default_factory=set)
    #: ``{media name: "image" | content type}``.
    media: dict = field(default_factory=dict)
    #: ``{system: (archive version, (version, manifest))}`` of the plugins with documents.
    systems: dict = field(default_factory=dict)
    #: ``{(table part, object id): fields}``: objects of a plugin the game's lock leaves out,
    #: as the check under ``_left_out_lock`` cleaned them, for the write.
    cleaned: dict = field(default_factory=dict)
    #: ``(part, archive id)`` of the objects counted in ``report.unfit``: stored marked
    #: ``unfit`` (``kind_recheck``), until their plugin's version in the game checks them.
    unfit: set = field(default_factory=set)
    report: Report = field(default_factory=Report)


# -- the checks --------------------------------------------------------------------------------


def _free_key(wanted):
    """``wanted``, or it with ``-2``, ``-3``… when a game has it."""
    base = wanted[:56] or "game"
    taken = set(
        Game.objects.filter(Q(key=base) | Q(key__startswith=f"{base}-")).values_list(
            "key", flat=True
        )
    )
    if base not in taken:
        return base
    number = 2
    while f"{base}-{number}" in taken:
        number += 1
    return f"{base}-{number}"


def _read_meta(archive, key, name):
    meta = archive.json(EXPORT_JSON)
    _check_schema(EXPORT_JSON, "export/v1/export.json", meta)
    if meta["protocol"] > PROTOCOL_VERSION:
        _refuse(
            _(
                "The archive comes from a newer Taflor (%(version)s, protocol %(protocol)s). "
                "Update this instance first."
            )
            % {"version": meta["taflor"], "protocol": meta["protocol"]}
        )
    problems = []
    for listed, folder in (
        (meta["tables"], "tables/"),
        (meta["documents"], "documents/"),
    ):
        if len(set(listed)) != len(listed):
            problems.append(_("a part is listed twice"))
        for part in listed:
            if not part.startswith(folder):
                problems.append(
                    _("%(part)s is listed as a part of %(folder)s")
                    % {"part": part, "folder": folder}
                )
            elif not archive.has(part):
                problems.append(_("%(part)s is missing") % {"part": part})
    if problems:
        _refuse(_("The archive's parts don't match export.json."), problems)
    game = meta["game"]
    if _json_size(game["settings"]) > SETTINGS_BYTES:
        _refuse(_("The game's settings are too large."))
    settings = dict(game["settings"])
    settings.pop(locks.SETTINGS_KEY, None)
    if key:
        if Game.objects.filter(key=key).exists():
            _refuse(_("A game has the key %(key)s already.") % {"key": key})
    else:
        key = _free_key(game["key"])
    wanted = Game(key=key, name=name or game["name"], system=game["system"])
    problems = _model_problems(wanted, ["settings"], "game")
    if problems:
        _refuse(_("The game can't be imported."), problems)
    plan = _Plan(meta=meta, key=key, name=wanted.name, settings=settings)
    # The cover came in 1.1.0: an older archive has none.
    _media_ref(plan, game.get("cover"), _IMAGE, "game", problems)
    return plan


def _media_ref(plan, name, kind, where, problems):
    """Note the media file ``name`` that ``where`` uses as ``kind``."""
    if name is None:
        return
    if kind != _IMAGE:
        extension = posixpath.splitext(name)[1].lstrip(".").lower()
        content_type = _MEDIA_TYPES.get(extension)
        if content_type is None or content_type.split("/")[0] != kind.split(":")[-1]:
            problems.append(
                _("%(where)s: %(name)s is no %(kind)s file")
                % {"where": where, "name": name, "kind": kind.split(":")[-1]}
            )
            return
        kind = content_type
    if plan.media.setdefault(name, kind) != kind:
        problems.append(_("%(name)s is used as two kinds of file") % {"name": name})


def _check_tables(archive, plan):
    table_ids, object_ids, problems = set(), set(), []
    for part in plan.meta["tables"]:
        found = archive.json(part)
        _check_schema(part, "export/v1/table.json", found)
        table = found["table"]
        where = f"{part} table"
        if table["id"] in table_ids:
            problems.append(_("%(where)s: the id is used twice") % {"where": where})
        table_ids.add(table["id"])
        problems += _model_problems(
            Table(
                name=table["name"],
                background_color=table["background_color"],
                settings=table["settings"],
                start_view=table["start_view"],
            ),
            ["game", "cloth_image"],
            where,
        )
        if _json_size(table["settings"]) > SETTINGS_BYTES:
            problems.append(
                _("%(where)s: its settings are too large") % {"where": where}
            )
        _media_ref(plan, table["cloth"], _IMAGE, where, problems)
        mine = set()
        for item in found["objects"]:
            where = f"{part} object {item['id']}"
            if item["id"] in object_ids:
                problems.append(_("%(where)s: the id is used twice") % {"where": where})
            object_ids.add(item["id"])
            mine.add(item["id"])
            problems += _object_problems(plan, item, where)
            if len(problems) >= 50:
                break
        combat = found["combat"]
        if combat is not None:
            tokens = [combatant["token"] for combatant in combat["combatants"]]
            if len(set(tokens)) != len(tokens) or not set(tokens) <= mine:
                problems.append(
                    _("%(part)s: a combatant is no token of its table, or twice")
                    % {"part": part}
                )
            if combat["active"] is not None and combat["active"] not in tokens:
                problems.append(
                    _("%(part)s: the active combatant isn't in the combat")
                    % {"part": part}
                )
        if len(problems) >= 50:
            break
    if problems:
        _refuse(_("The archive's tables can't be imported."), problems)


def _object_problems(plan, item, where):
    problems = _model_problems(
        TableObject(
            kind=item["kind"],
            name=item["name"],
            layer=item["layer"],
            x=item["x"],
            y=item["y"],
            width=item["width"],
            height=item["height"],
            rotation=item["rotation"],
            z=item["z"],
        ),
        ["id", "table", "created_by", "file", "data", "source", "fog_explored"],
        where,
    )
    if _too_deep(item["data"], MAX_DATA_DEPTH) or len(json.dumps(item["data"])) > (
        MAX_DATA_BYTES
    ):
        problems.append(
            _("%(where)s: its data is larger or deeper than an object's may be")
            % {"where": where}
        )
    if item["fog_explored"] is not None:
        try:
            explored = base64.b64decode(item["fog_explored"], validate=True)
        except (binascii.Error, ValueError):
            problems.append(_("%(where)s: its fog is no base64") % {"where": where})
        else:
            if not fog.readable_mask(explored):
                problems.append(
                    _("%(where)s: its explored fog is not readable") % {"where": where}
                )
    if item["source"] is not None and item["kind"] != TableObject.KIND_TOKEN:
        problems.append(_("%(where)s: only tokens have a source") % {"where": where})
    kind = item["kind"] if item["kind"].startswith("media:") else _IMAGE
    _media_ref(plan, item["file"], kind, where, problems)
    return problems


def _check_documents(archive, plan):
    """The documents' structure and core limits: ``{system: {(type, subtype): highest
    schema_version}}`` and the counts and sizes per system."""
    found_limits = document_limits()
    seen, tops, levels, usage, problems = {}, set(), {}, {}, []
    for part in plan.meta["documents"]:
        content = archive.json(part)
        _check_schema(part, "export/v1/documents.json", content)
        for document in content["documents"]:
            where = f"{part} {document['id']}"
            if document["id"] in seen:
                problems.append(_("%(where)s: the id is used twice") % {"where": where})
            parent = document["parent"]
            if parent is not None and (
                parent not in tops or seen.get(parent) != document["system"]
            ):
                problems.append(
                    _(
                        "%(where)s: its parent is no top-level document of its system "
                        "before it"
                    )
                    % {"where": where}
                )
            seen[document["id"]] = document["system"]
            if parent is None:
                tops.add(document["id"])
            try:
                size = store._check_core(
                    document["name"], document["data"], found_limits
                )
            except errors.DocumentError as error:
                problems.append(f"{where}: {error}")
                continue
            key = (document["type"], document["subtype"])
            mine = levels.setdefault(document["system"], {})
            mine[key] = max(mine.get(key, 0), document["schema_version"])
            count, total = usage.get(document["system"], (0, 0))
            usage[document["system"]] = (count + 1, total + size)
            _media_ref(plan, document["image"], _IMAGE, where, problems)
            if len(problems) >= 50:
                break
        if len(problems) >= 50:
            break
    for system, (count, total) in sorted(usage.items()):
        if (
            count > found_limits["quota_documents"]
            or total > found_limits["quota_bytes"]
        ):
            problems.append(
                _(
                    "%(system)s: %(count)s documents of %(size)s MB, more than a game may "
                    "have"
                )
                % {"system": system, "count": count, "size": total // (1024 * 1024)}
            )
    if problems:
        _refuse(_("The archive's documents can't be imported."), problems)
    plan.document_ids = set(seen)
    return levels


def _installed_versions(plugin_id):
    """``[(version, manifest)]`` of ``plugin_id`` installed for the whole instance, newest
    first. A version a catalogue blocks, or that was switched off as malware, counts as not
    installed: an import never pins it in the new game (SPEC §10.12)."""
    found = []
    statuses = catalogues.statuses()
    for version, manifest, sha256, switched_off in PluginRecord.objects.filter(
        game=None, bundled=False, plugin_id=plugin_id
    ).values_list("version", "manifest", "sha256", "switched_off"):
        status = catalogues.status_of(plugin_id, version, sha256, found=statuses)
        if switched_off or (status is not None and status.blocked):
            continue
        try:
            found.append((semver.Version.parse(version), version, manifest))
        except ValueError:
            continue
    return [
        (version, manifest) for _key, version, manifest in sorted(found, reverse=True)
    ]


def _fits(manifest, wanted):
    """Whether ``manifest`` declares every ``(type, subtype)`` of ``wanted`` at its
    ``schema_version`` or later."""
    types = manifest.get("types") if isinstance(manifest, dict) else None
    types = types if isinstance(types, dict) else {}
    for (type_, subtype), have in wanted.items():
        declared = types.get(type_)
        declared = declared.get(subtype) if isinstance(declared, dict) else None
        declared = declared.get("schemaVersion") if isinstance(declared, dict) else None
        if (
            isinstance(declared, bool)
            or not isinstance(declared, int)
            or declared < have
        ):
            return False
    return True


def _plan_lock(plan, levels):
    """The new game's stored lock (``settings["plugins"]``) from the archive's, and the
    plugin version for each plugin with documents. ``ImportRefused`` for documents of a
    plugin the instance lacks at a version that fits them."""
    archived = {entry["id"]: entry for entry in plan.meta["lock"]}
    stored = plan.meta["game"]["settings"].get(locks.SETTINGS_KEY)
    off = stored.get(locks.OFF) if isinstance(stored, dict) else None
    bundled_ids = set(bundled.plugin_ids())
    off = sorted(
        {item for item in off if item in bundled_ids} if isinstance(off, list) else ()
    )
    pins, report, refused = {}, plan.report, []
    for plugin_id in sorted(set(archived) | set(levels)):
        entry = archived.get(plugin_id)
        archive_version = entry["version"] if entry else "?"
        wanted = levels.get(plugin_id)
        if plugin_id in bundled_ids:
            if wanted:
                refused.append(f"{plugin_id}@{archive_version}")
            continue
        installed = _installed_versions(plugin_id)
        if wanted:
            usable = [item for item in installed if _fits(item[1], wanted)]
            exact = [item for item in usable if item[0] == archive_version]
            chosen = (exact or usable or [None])[0]
            if chosen is None:
                refused.append(f"{plugin_id}@{archive_version}")
                continue
            plan.systems[plugin_id] = (archive_version, chosen)
        elif installed:
            exact = [item for item in installed if item[0] == archive_version]
            chosen = (exact or installed)[0]
        else:
            report.missing.append(f"{plugin_id}@{archive_version}")
            continue
        pins[plugin_id] = chosen[0]
        if chosen[0] != archive_version:
            report.moved.append((plugin_id, archive_version, chosen[0]))
    if refused:
        _refuse(
            _(
                "The archive has documents of plugins this instance hasn't installed at a "
                "version that takes them: %(plugins)s."
            )
            % {"plugins": ", ".join(refused)}
        )
    value = {locks.OFF: off, locks.PINS: dict(sorted(pins.items()))}
    if off or pins:
        plan.settings[locks.SETTINGS_KEY] = value


def _resolved_lock(plan):
    """The lock the new game will have, resolved for an unsaved game; ``ImportRefused`` when
    it leaves out a plugin the documents need."""
    game = Game(
        key=plan.key, system=plan.meta["game"]["system"], settings=plan.settings
    )
    lock = locks.resolve(game)
    have = {member.id: member for member in lock.members or ()}
    for plugin_id, (archive_version, (version, _manifest)) in plan.systems.items():
        member = have.get(plugin_id)
        if member is None or member.version != version:
            drop = next((d for d in lock.drops if d.plugin_id == plugin_id), None)
            _refuse(
                _("%(plugin)s@%(version)s can't be used in the game: %(reason)s")
                % {
                    "plugin": plugin_id,
                    "version": archive_version,
                    "reason": drop.message if drop else _("it is left out"),
                }
            )
    plan.lock = lock
    return game


def _left_out_lock(plan):
    """A lock with this instance's plugins that the new game's lock leaves out: the bundled
    ones it has off and the newest version of each one installed for the instance that it
    doesn't pin. Their objects are checked under it, so a GM who turns such a plugin on
    later gets data its ``dataSchema`` took. None when the game's lock leaves none out."""
    have = set(plan.lock.ids())
    stored = plan.settings.get(locks.SETTINGS_KEY)
    pins = dict(stored.get(locks.PINS) or {}) if isinstance(stored, dict) else {}
    installed = (
        PluginRecord.objects.filter(game=None, bundled=False)
        .order_by()
        .values_list("plugin_id", flat=True)
        .distinct()
    )
    for plugin_id in sorted(set(installed) - have - set(pins)):
        versions = _installed_versions(plugin_id)
        if versions:
            pins[plugin_id] = versions[0][0]
    if set(pins) <= have and set(bundled.plugin_ids()) <= have:
        return None
    settings = {
        **plan.settings,
        locks.SETTINGS_KEY: {locks.OFF: [], locks.PINS: dict(sorted(pins.items()))},
    }
    wider = locks.resolve(
        Game(key=plan.key, system=plan.meta["game"]["system"], settings=settings)
    )
    return wider if set(wider.ids()) - have else None


def _left_out(kind, plan, wider):
    """The member of ``wider`` whose plugin ``kind`` belongs to, when the game's lock leaves
    that plugin out, else None."""
    plugin, _colon, name = (
        kind.partition(":") if isinstance(kind, str) else ("", "", "")
    )
    if wider is None or not name or plugin in plan.lock.ids():
        return None
    return next((member for member in wider.members or () if member.id == plugin), None)


def _kept_unfit(table, item, part, plan):
    """Whether ``item``, which its plugin kind's checks refuse under the game's lock, passes
    every other check: then it is kept for the write and counted (see ``_check_table_data``)."""
    spec = (
        plan.lock.kinds().get(item["kind"]) if isinstance(item["kind"], str) else None
    )
    member = spec and next(
        (member for member in plan.lock.members or () if member.id == spec.plugin), None
    )
    if member is None:
        return False
    try:
        cleaned = cleaning.clean_object(table, item, fitting=False)
    except ProtocolError:
        return False
    plan.cleaned[(part, item["id"])] = cleaned
    plan.unfit.add((part, item["id"]))
    name = f"{member.id}@{member.version}"
    plan.report.unfit[name] = plan.report.unfit.get(name, 0) + 1
    return True


def _check_table_data(archive, plan, game):
    """Every table's settings and every object's data as a create checks them
    (``transfer.cleaning``), under the new game's lock.

    An object of a plugin the lock leaves out but this instance has installed is checked
    under ``_left_out_lock`` too. Data that passes is written as that check cleaned it.
    Data that doesn't fit the installed version (a kind it dropped, a ``dataSchema`` it
    changed) doesn't refuse the archive: the object came from a game that had the plugin
    off, where it was a fallback, and it stays one, unchanged and counted in the report's
    ``unfit``. Refusing would block an archive the GM can't fix, and dropping the objects
    would lose them. The same holds for an object of a plugin the lock has on that its kind's
    checks refuse: the source game kept it marked ``unfit`` (``kind_recheck``). Such objects
    are stored marked ``unfit``, so the table shows them as fallbacks."""
    problems = []
    wider = _left_out_lock(plan)
    for part in plan.meta["tables"]:
        found = archive.json(part)
        table = Table(game=game, settings={})
        with locks.using(plan.lock):
            try:
                cleaning.clean_table(table, found["table"])
            except ProtocolError as error:
                problems.append(f"{part} table: {error}")
        for item in found["objects"]:
            member = _left_out(item["kind"], plan, wider)
            if member is not None:
                with locks.using(wider):
                    try:
                        plan.cleaned[(part, item["id"])] = cleaning.clean_object(
                            table, item
                        )
                        continue
                    except ProtocolError:
                        name = f"{member.id}@{member.version}"
                        plan.report.unfit[name] = plan.report.unfit.get(name, 0) + 1
                        plan.unfit.add((part, item["id"]))
            with locks.using(plan.lock):
                try:
                    cleaning.clean_object(table, item)
                except ProtocolError as error:
                    if not _kept_unfit(table, item, part, plan):
                        problems.append(f"{part} object {item['id']}: {error}")
            if len(problems) >= 50:
                break
        if len(problems) >= 50:
            break
    if problems:
        message = _("Objects of the archive don't pass the table's checks.")
        if plan.report.missing:
            message += " " + _(
                "Some may need plugins this instance hasn't installed: %(plugins)s."
            ) % {"plugins": ", ".join(plan.report.missing)}
        _refuse(message, problems)


def _check_document_schemas(archive, plan, game):
    """Every document at the installed ``schemaVersion`` against its type's schema."""
    found_limits = document_limits()
    entries, problems = {}, []
    for part in plan.meta["documents"]:
        for document in archive.json(part)["documents"]:
            key = (document["system"], document["type"], document["subtype"])
            try:
                entry = entries.get(key) or entries.setdefault(
                    key, schemas.entry(game, plan.lock, *key)
                )
                if document["schema_version"] == entry.schema_version:
                    schemas.validate(entry, document["data"], found_limits["max_depth"])
            except errors.DocumentError as error:
                problems.append(f"{part} {document['id']}: {error}")
                if len(problems) >= 50:
                    break
    if problems:
        _refuse(_("Documents of the archive don't fit their schemas."), problems)


def _check_media(archive, plan, folder):
    """Check every media file as an upload and keep the checked content in ``folder``:
    ``{name: (path, extension)}``."""
    limit = conf.setting("TABLE_MAX_UPLOAD_MB") * 1024 * 1024
    checked, problems = {}, []
    for number, (name, kind) in enumerate(sorted(plan.media.items())):
        if not archive.has(name):
            problems.append(_("%(name)s is missing") % {"name": name})
            continue
        if archive.size(name) > limit:
            problems.append(
                _("%(name)s is larger than the %(limit)s MB an upload may have")
                % {"name": name, "limit": limit // (1024 * 1024)}
            )
            continue
        target = Path(folder) / str(number)
        try:
            with archive.media(name) as source, open(target, "wb") as out:
                shutil.copyfileobj(source, out, 1024 * 1024)
            with open(target, "rb") as upload:
                if kind == _IMAGE:
                    wrapped = File(upload)
                    extension, _width, _height, content = prepare_image(wrapped)
                    if content is not wrapped:
                        content.seek(0)
                        with open(f"{target}.checked", "wb") as out:
                            shutil.copyfileobj(content, out, 1024 * 1024)
                        target = Path(f"{target}.checked")
                elif media_matches_type(upload, kind):
                    extension = MEDIA_EXTENSIONS[kind]
                else:
                    raise UploadError(_("The file is no %(kind)s.") % {"kind": kind})
        except UploadError as error:
            problems.append(f"{name}: {error}")
            continue
        except (OSError, EOFError, ValueError) as error:
            problems.append(f"{name}: {error}")
            continue
        checked[name] = (target, extension)
    if problems:
        _refuse(_("Files of the archive can't be imported."), problems)
    return checked


# -- writing -----------------------------------------------------------------------------------


class _Files:
    """The checked media, saved into a field file each time a record uses one."""

    def __init__(self, checked, report):
        self.checked = checked
        self.report = report

    def save(self, field_file, name):
        if name is None:
            return
        path, extension = self.checked[name]
        with open(path, "rb") as content:
            save_file(
                field_file, f"{uuid.uuid4().hex}.{extension}", File(content), False
            )
        self.report.media += 1


def _write_tables(archive, plan, game, user, files, documents):
    report = plan.report
    for part in plan.meta["tables"]:
        found = archive.json(part)
        record = found["table"]
        table = Table(game=game, name=record["name"], settings={})
        cleaned = cleaning.clean_table(table, record)
        table.background_color = cleaned["background_color"]
        table.start_view = cleaned["start_view"]
        table.settings = cleaned["settings"]
        files.save(table.cloth_image, record["cloth"])
        table.save()
        ids, objects = {}, []
        for item in found["objects"]:
            source = item["source"]
            if source is not None:
                if source["provider"] == DOCS and source["id"] in documents:
                    source = {**source, "id": str(documents[source["id"]])}
                else:
                    source = None
                    report.dropped_sources += 1
            obj = TableObject(
                id=uuid.uuid4(),
                table=table,
                kind=item["kind"],
                **(
                    plan.cleaned.get((part, item["id"]))
                    or cleaning.clean_object(table, item)
                ),
                source=source,
                fog_explored=base64.b64decode(item["fog_explored"])
                if item["fog_explored"]
                else b"",
                # Worked out below: the archive's flag held for the source
                # game's controllers and owners, which the import drops.
                fogged=False,
                unfit=(part, item["id"]) in plan.unfit,
                created_by=user,
            )
            files.save(obj.file, item["file"])
            ids[item["id"]] = obj.pk
            objects.append(obj)
        TableObject.objects.bulk_create(objects, batch_size=1000)
        hooks.objects_created(objects)
        fog.lock(table)
        fog.refresh_fogged(table)
        report.objects += len(objects)
        if found["combat"] is not None:
            _write_combat(table, found["combat"], ids)
        report.tables += 1


def _write_combat(table, record, ids):
    combat = Combat.objects.create(
        table=table, round=record["round"], started=record["started"]
    )
    active = None
    for item in record["combatants"]:
        combatant = Combatant.objects.create(
            combat=combat,
            token_id=ids[item["token"]],
            initiative=item["initiative"],
            tiebreak=item["tiebreak"] or 0,
            joined_round=item["joined_round"],
        )
        if item["token"] == record["active"]:
            active = combatant
    if active is not None:
        combat.active = active
        combat.save(update_fields=["active"])


def _write_documents(archive, plan, game, user, files):
    """Store the documents; ``{archive id: new id}``."""
    ids = {}
    for part in plan.meta["documents"]:
        batch = []
        for record in archive.json(part)["documents"]:
            top = record["parent"] is None
            document = Document(
                id=uuid.uuid4(),
                game=game,
                system=record["system"],
                type=record["type"],
                subtype=record["subtype"],
                schema_version=record["schema_version"],
                name=record["name"],
                data=record["data"],
                parent_id=None if top else ids[record["parent"]],
                # The importing user owns what the archive had owners for; an embedded
                # document has its parent's access, as the store makes it (§11.4).
                owner=user if top else None,
                default_access=record["default_access"] if top else access.NONE,
                size=store.size_of(record["name"], record["data"]),
            )
            files.save(document.image, record["image"])
            ids[record["id"]] = document.pk
            batch.append(document)
        Document.objects.bulk_create(batch, batch_size=1000)
        plan.report.documents += len(batch)
    return ids


def _migrate(plan, game, command):
    """Move the documents below the installed ``schemaVersion`` up, with the caller's
    migration budget."""
    for plugin_id, (archive_version, after) in sorted(plan.systems.items()):
        everything = plugin_id == game.system and (
            after[1].get("kind") == schemas.SYSTEM_KIND
        )
        try:
            plan.report.migrated += migrations.migrate(
                game,
                plan.lock,
                plugin_id,
                archive_version,
                after,
                types=None if everything else (schemas.PLUGIN_STATE,),
            )
        except locks.LockRefused as refused:
            if migrations.budget_spent():
                _refuse(
                    _(
                        "Migrating the archive's documents of %(plugin)s takes longer than "
                        "a page may. Import it on the server: %(command)s"
                    )
                    % {"plugin": plugin_id, "command": command}
                )
            _refuse(refused.message)


def _cover_picture(plan, files):
    """The archive's cover picture, checked like any picture and then encoded as an uploaded
    cover is (``covers.encode``: a 960x540 WebP), or None. ``ImportRefused`` when it doesn't
    encode."""
    name = plan.meta["game"].get("cover")
    if name is None:
        return None
    path, extension = files.checked[name]
    try:
        with open(path, "rb") as content:
            return covers.encode(File(content, name=f"cover.{extension}"))
    except (UploadError, OSError) as error:
        _refuse(_("Files of the archive can't be imported."), [f"{name}: {error}"])


def _cover(record, game, picture, report):
    """The archive's cover for the new ``game``: its encoded ``picture``, and its default cover
    where this instance has it, else the one ``api.create_game`` gives."""
    art = record.get("cover_art", "")
    game.cover_art = (
        art
        if art in covers.DEFAULT_COVERS
        else covers.default_for(Game.objects.count())
    )
    if picture is not None:
        save_file(game.cover, "cover.webp", ContentFile(picture), False)
        report.media += 1


def import_game(
    path, user, *, key=None, name=None, command="taflor game import <file>"
):
    """A new game from the archive at ``path``, led by ``user`` (``TableHost.game_imported``).
    ``key`` and ``name`` instead of the archive's. ``command`` is what a refusal for too
    much migration names. Returns a ``Report``. ``ImportRefused`` with the reasons, and
    then nothing was written."""
    with Archive(path) as archive:
        plan = _read_meta(archive, key, name)
        _check_tables(archive, plan)
        levels = _check_documents(archive, plan)
        _plan_lock(plan, levels)
        unsaved = _resolved_lock(plan)
        _check_table_data(archive, plan, unsaved)
        _check_document_schemas(archive, plan, unsaved)
        with tempfile.TemporaryDirectory(dir=export.work_dir()) as folder:
            files = _Files(_check_media(archive, plan, folder), plan.report)
            cover = _cover_picture(plan, files)
            with remove_files_on_error(), transaction.atomic():
                game = Game(
                    key=plan.key,
                    name=plan.name,
                    system=plan.meta["game"]["system"],
                    settings=plan.settings,
                    public_view=plan.meta["game"]["public_view"],
                )
                _cover(plan.meta["game"], game, cover, plan.report)
                game.save()
                get_host().game_imported(game, user)
                documents = _write_documents(archive, plan, game, user, files)
                with locks.using(plan.lock):
                    _write_tables(archive, plan, game, user, files, documents)
                _migrate(plan, game, command)
    plan.report.game = game
    return plan.report
