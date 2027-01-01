"""3D props on the table: the library, prop objects' data and size.

The library (``TableProp``) is content kept in the admin; a table offers the
active props (``TablePropQuerySet.active``) its host lets it have
(``TableHost.table_props``, all by default). A table object of kind ``prop`` names
one by ``data.prop``; ``data.light`` (default true) switches its light off.
See "3D props" in README.md.
"""

from django.db.models import Q
from django.utils.translation import gettext as _

from taflor_server import protocol
from taflor_server.host import get_host
from taflor_server.models import TableObject, TableProp
from taflor_server.protocol import ProtocolError

# A prop off any grid, and the smallest one on a grid, in px.
DEFAULT_SIZE = 64
MIN_SIZE = 24
DATA_KEYS = ("prop", "light")


def offered(table):
    """The props ``table`` offers: the active ones its host lets it have."""
    return get_host().table_props(table, TableProp.objects.active())


def library(table):
    """The props a table's GM picks from, in library order."""
    return [prop.as_dict() for prop in offered(table)]


def state_props(table):
    """``state.props``: the active props plus every prop an object of the table uses.

    Props used on the table come along even when they are no longer active,
    so what lies on the table still renders.
    """
    used = {
        data.get("prop")
        for data in table.tableobject_set.filter(
            kind=TableObject.KIND_PROP
        ).values_list("data", flat=True)
        if isinstance(data, dict)
    }
    available = offered(table).values("pk")
    props = TableProp.objects.filter(
        Q(pk__in=available) | Q(identifier__in=used - {None})
    )
    return {prop.identifier: prop.as_dict() for prop in props}


def available_prop(table, identifier):
    """The offered prop ``identifier``; raise if there is none."""
    if not isinstance(identifier, str):
        raise ProtocolError(_("unknown prop"))
    prop = offered(table).filter(identifier=identifier).first()
    if prop is None:
        raise ProtocolError(_("unknown prop"))
    return prop


def prop_data(table, current, patch):
    """Check a prop object's ``data`` patch; a changed ``prop`` must be available."""
    unknown = protocol.unknown_data_keys(patch, DATA_KEYS)
    if unknown:
        raise ProtocolError(
            _("unknown prop data %(keys)s") % {"keys": ", ".join(unknown)}
        )
    if "light" in patch and not isinstance(patch["light"], bool):
        raise ProtocolError(_("light must be a boolean"))
    if "prop" in patch and patch["prop"] != (current or {}).get("prop"):
        available_prop(table, patch["prop"])
    return patch


def box_size(table, prop, x, y):
    """The square box (px) of ``prop`` dropped at x/y.

    On a battlemap: ``size`` metres in the grid's unit, divided by the cell's
    ``amount`` and times its ``size`` in px, at least ``MIN_SIZE``: on a grid in
    km or mi nearly every prop gets that. Off the maps: ``DEFAULT_SIZE``.
    """
    battlemap = protocol.battlemap_at(protocol._battlemaps(table), x, y)
    if battlemap is None:
        return DEFAULT_SIZE
    grid = battlemap.data.get("grid") or {}
    try:
        amount = protocol.clean_amount(grid.get("amount", 1))
        unit = protocol.clean_unit(grid.get("unit", "m"))
    except ProtocolError:
        amount, unit = 1, "m"
    length = prop.size / protocol.GRID_UNITS[unit]
    px = length / amount * protocol._grid_size(battlemap)
    return max(MIN_SIZE, round(px, 2))
