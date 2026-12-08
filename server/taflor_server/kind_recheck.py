"""The stored objects of a plugin's kinds, checked again when the plugin's version in a game
changes (SPEC §7.7).

A kind's checks run when an object is made or changed. Objects stored earlier can meet a
version they were never checked against: the plugin was off and comes back on, the game moves
to a version with a stricter ``dataSchema``, or an import brought objects of a plugin the game
had off. So ``documents.migrations.check_lock_change`` calls ``recheck`` for every plugin whose
version in the game changes (an enable, an update, a rollback, a pin, a reinstall), inside the
lock change's transaction, with the game's row locked.

Each object of the plugin's kinds in the new version is checked as a new one is
(``plugin_kinds.clean_new``): its layer is the kind's, and its data with the kind's default
data under it matches the ``dataSchema``. An object that passes is kept, with the defaults
filled in where it lacked them. One that fails is marked ``unfit`` and kept as it is: the
table shows it as a fallback object (name and kind), and nothing is deleted. A later version
that takes it, or a change that makes its data fit, clears the mark. Objects of a kind the new
version doesn't declare are fallbacks as objects of an unavailable kind, and lose a mark an
earlier version gave them.

The work shares the budget of the documents' migration (``migrations.REQUEST_WORK``): a page
refuses the change when the game has more than it may check while holding the game, and names
the CLI, which runs it ``unbounded``.
"""

from django.db.models import Count, Sum, TextField
from django.db.models.functions import Cast, Length
from django.utils import timezone
from django.utils.translation import ngettext

from taflor_server import hooks, plugin_kinds
from taflor_server.models import TableObject

#: The work of one object (``migrations.REQUEST_WORK``'s units) besides its bytes and the
#: steps of its validation, as a document's.
OBJECT_WORK = 300


def _too_much(game, plugin_id, version, count):
    from taflor_server.documents.migrations import MIGRATION
    from taflor_server.locks import LockRefused

    return LockRefused(
        MIGRATION,
        ngettext(
            "Checking %(count)s object of %(plugin)s takes longer than a page may hold the "
            "game. Run it on the server: taflor plugin enable %(plugin)s --version "
            "%(version)s --game %(game)s",
            "Checking %(count)s objects of %(plugin)s takes longer than a page may hold "
            "the game. Run it on the server: taflor plugin enable %(plugin)s --version "
            "%(version)s --game %(game)s",
            count,
        )
        % {"count": count, "plugin": plugin_id, "version": version, "game": game.key},
    )


def check(spec, layer, data, *, budget=plugin_kinds.CHECK_BUDGET, spent=None):
    """``data`` as a new object of ``spec``'s kind on ``layer`` would be stored (the kind's
    default data under it), or None when a new one would be refused, checked within ``budget``
    validation steps (``spent``, a list, gets the steps taken). Data too large to check within
    the kind's own ``CHECK_BUDGET`` fails. ``plugin_kinds.OutOfBudget`` only when ``budget``
    is below that and runs out."""
    from taflor_server.data_policies import EXT
    from taflor_server.protocol import ProtocolError

    if layer != spec.layer or not isinstance(data, dict):
        return None
    merged = {**spec.default_data, **data}
    try:
        error = plugin_kinds.first_error(
            spec.validator,
            {key: value for key, value in merged.items() if key != EXT},
            budget=budget,
            spent=spent,
        )
    except plugin_kinds.OutOfBudget:
        if budget < plugin_kinds.CHECK_BUDGET:
            raise
        return None
    except ProtocolError:
        # Nested too deep, or a number past the safe range.
        return None
    return None if error is not None else merged


def recheck(game, lock, plugin_id, version):
    """Check the objects of ``game``'s tables whose kind is one of ``plugin_id``'s in ``lock``
    (the game's new lock, ``version`` of the plugin) and mark those that fail (see the
    module). Returns ``(checked, unfit)``. The changed objects go to their tables after the
    commit. ``LockRefused`` when the work doesn't fit the run's budget."""
    from taflor_server import api
    from taflor_server.documents import migrations

    specs = {
        kind: spec for kind, spec in lock.kinds().items() if spec.plugin == plugin_id
    }
    _forget_dropped(game, plugin_id, specs)
    if not specs:
        return 0, 0
    mine = TableObject.objects.filter(table__game=game, kind__in=specs)
    # The size first, so a game past the budget is refused before any row is locked.
    totals = mine.aggregate(
        count=Count("pk"), size=Sum(Length(Cast("data", TextField())))
    )
    count = totals["count"] or 0
    if not count:
        return 0, 0
    budget = migrations.current_budget()
    if not budget.charge(
        count * OBJECT_WORK + (totals["size"] or 0) // migrations.BYTES_PER_WORK
    ):
        raise _too_much(game, plugin_id, version, count)
    changed, rewritten, unfit = [], [], 0
    for obj in (
        mine.select_for_update(of=("self",)).select_related("table").order_by("pk")
    ):
        allowed = plugin_kinds.CHECK_BUDGET
        if budget.left is not None:
            allowed = min(allowed, max(budget.left, 0))
        spent = []
        try:
            data = check(
                specs[obj.kind], obj.layer, obj.data, budget=allowed, spent=spent
            )
        except plugin_kinds.OutOfBudget:
            raise _too_much(game, plugin_id, version, count) from None
        budget.charge(spent[0] if spent else 0)
        if data is None:
            unfit += 1
            if not obj.unfit:
                obj.unfit = True
                changed.append(obj)
        elif obj.unfit or data != obj.data:
            if data != obj.data:
                rewritten.append(obj)
            obj.unfit = False
            obj.data = data
            changed.append(obj)
    if changed:
        now = timezone.now()
        for obj in changed:
            obj.modified_at = now
        TableObject.objects.bulk_update(
            changed, ["unfit", "data", "modified_at"], batch_size=500
        )
        # A new version that rewrote an object's data changed it. One only marked or
        # cleared ``unfit``, which the server derives, didn't.
        hooks.objects_changed(rewritten, ["unfit", "data", "modified_at"])
        api.publish_objects(changed)
    return count, unfit


def _forget_dropped(game, plugin_id, specs):
    """Clear the mark of ``game``'s objects of ``plugin_id``'s kinds that the new version
    doesn't declare: they are fallbacks as objects of an unavailable kind, and nothing of the
    version refused them. The game page's count then holds only what the version refuses."""
    from taflor_server import api

    dropped = list(
        TableObject.objects.filter(
            table__game=game, kind__startswith=f"{plugin_id}:", unfit=True
        )
        .exclude(kind__in=specs)
        .select_for_update(of=("self",))
        .select_related("table")
    )
    if dropped:
        for obj in dropped:
            obj.unfit = False
        TableObject.objects.bulk_update(dropped, ["unfit"], batch_size=500)
        api.publish_objects(dropped)


def recheck_games(plugin_id, games):
    """Check the objects of ``plugin_id``'s kinds in each of ``games`` whose lock has the
    plugin, against the version it has there, with the game's row locked: for a version that
    changed without a lock change, such as one the operator forces in ``taflor.toml``
    (``taflor plugin recheck``). Yields ``(game, version, checked, unfit)``. Run it within
    ``migrations.unbounded()`` for games of any size."""
    from django.db import transaction

    from taflor_server import locks
    from taflor_server.models import Game

    for game in games:
        with transaction.atomic():
            game = Game.objects.select_for_update().get(pk=game.pk)
            lock = locks.resolve(game)
            member = next(
                (item for item in lock.members or () if item.id == plugin_id), None
            )
            if member is None:
                continue
            checked, unfit = recheck(game, lock, plugin_id, member.version)
        yield game, member.version, checked, unfit


def unfit_counts(game):
    """``{plugin id: count}`` of ``game``'s objects marked ``unfit``, for the GM."""
    rows = (
        TableObject.objects.filter(table__game=game, unfit=True)
        .values_list("kind")
        .annotate(count=Count("pk"))
        .order_by()
    )
    counts = {}
    for kind, number in rows:
        plugin = kind.split(":", 1)[0]
        counts[plugin] = counts.get(plugin, 0) + number
    return counts
