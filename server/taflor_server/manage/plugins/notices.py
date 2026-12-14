"""The management banner for blocked plugins (SPEC §10.12): on every screen, the dashboard and
the plugin list among them, and in the icon bar's count (``manage.status``).

An instance admin sees every installed version that a catalogue in use blocks. A game master
sees those their games use.
"""

from django.utils.translation import gettext as _

from taflor_server.installs import catalogues
from taflor_server.manage.banners import Banner


def _line(record, status):
    return _("%(plugin)s: blocked by %(catalog)s, still running. %(reason)s") % {
        "plugin": f"{record.plugin_id} {record.version}",
        "catalog": status.catalog,
        "reason": status.reason,
    }


def banner(request):
    """The banner for ``request``'s user, or None when nothing they see is blocked."""
    access = request.manage
    if not access.is_admin and not access.led_game_ids:
        return None
    game_ids = None if access.is_admin else set(access.led_game_ids)
    found = catalogues.blocked_installs(game_ids=game_ids)
    if not found:
        return None
    return Banner(
        title=_("A catalogue blocks an installed plugin"),
        text=_(
            "Open the plugin's page under Plugins to switch it off everywhere, uninstall it "
            "or install a fixed version."
        )
        if access.is_admin
        else _("The instance admin decides what happens to it."),
        items=[_line(record, status) for record, status in found],
        count_items=True,
    )
