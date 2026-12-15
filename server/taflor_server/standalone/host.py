"""The standalone host (SPEC §4.3, §4.5, §5.8): roles from game membership.

A member of a table's game plays with the role of their ``Membership``. If
the game allows public viewing, anyone else may watch, logged in or not, as a
viewer. Everyone else is denied: an instance admin too, who leads only the
games they belong to.
"""

from django.urls import NoReverseMatch, reverse
from django.utils.translation import gettext as _

from taflor_server import api, bundled, locks
from taflor_server.host import (
    ROLE_DENIED,
    ROLE_GM,
    ROLE_PLAYER,
    ROLE_VIEWER,
    TRANSFER_BOTH,
    DefaultHost,
    Member,
)
from taflor_server.manage.games.links import screen_url
from taflor_server.standalone.models import Membership

ROLES = {ROLE_GM, ROLE_PLAYER, ROLE_VIEWER}


def member_name(user):
    """The name people see: a game account's own username, else the user's."""
    account = getattr(user, "game_account", None)
    return account.username if account is not None else user.get_username()


def instance_name(account):
    """A game account's name on the whole instance (the audit log): its username with its
    game's name, so it can't pass for an instance account of the same name. Game names
    aren't unique: two games of the same name give the same text, and an audit row's
    ``game`` tells them apart (SPEC §11.1)."""
    return f"{account.username} ({account.game.name})"


def has_actors(game):
    """Whether ``game``'s system declares actor types (``documents.tokens.actor_types``):
    the table's "Characters" drawer lists them."""
    from taflor_server.documents import tokens

    return system_declares_documents(game) and bool(tokens.actor_types(game))


def system_declares_documents(game):
    """Whether ``game``'s system is a plugin in its lock that declares document types. No
    query for a game without one or with a bundled system (bundled plugins declare no
    types)."""
    if not game.system or game.system in bundled.plugin_ids():
        return False
    lock = locks.current()
    if lock is None or lock.game_pk != game.pk:
        lock = locks.resolve(game)
    members = lock.members
    if members is None:
        members = [plugin for plugin in bundled.plugins() if plugin.id == game.system]
    for member in members:
        if member.id == game.system and member.kind == "system":
            types = member.manifest.get("types")
            return isinstance(types, dict) and any(
                name != "plugin-state" for name in types
            )
    return False


def _link(name, label, *args):
    """``{"url", "label"}`` of the URL named ``name``, None where it isn't mounted."""
    try:
        return {"url": reverse(name, args=args), "label": label}
    except NoReverseMatch:
        return None


def _game_settings_link(game):
    """The link to ``game``'s management screens (``manage.games.links``), None where they
    aren't mounted."""
    try:
        return {"url": screen_url(game), "label": _("Game settings")}
    except NoReverseMatch:
        return None


def _hint(text, *links):
    """A hint of ``TableHost.empty_hints``: ``text`` and the links that are there."""
    links = [link for link in links if link]
    return {"text": text, "links": links} if links else {"text": text}


def _plugins_link(user):
    """The management UI's plugins, for an instance admin."""
    from taflor_server.installs.policy import is_instance_admin

    return _link("manage:plugins", _("Plugins")) if is_instance_admin(user) else None


def _may_add_props(user):
    """Whether ``user`` adds props: an instance admin, in the management UI's props
    library."""
    from taflor_server.installs.policy import is_instance_admin

    return is_instance_admin(user)


class StandaloneHost(DefaultHost):
    id = "standalone"

    def role_for(self, table, user):
        if user is not None and user.is_authenticated:
            role = (
                Membership.objects.filter(game_id=table.game_id, user=user)
                .values_list("role", flat=True)
                .first()
            )
            if role in ROLES:
                return role
        # The core reads ``public_view`` afresh before each role check of a
        # connected socket (``is_still_member``).
        return ROLE_VIEWER if table.game.public_view else ROLE_DENIED

    def gm_user_ids(self, table):
        """The game's GMs, the earliest first."""
        return list(
            Membership.objects.filter(game_id=table.game_id, role=ROLE_GM)
            .order_by("created_at", "pk")
            .values_list("user_id", flat=True)
        )

    def display_name(self, user, table=None):
        """A game account's own username at its game's tables, with the game's name
        anywhere else (``instance_name``). Never the synthesized ``ga+`` name (SPEC §4.1)."""
        account = getattr(user, "game_account", None)
        if account is None:
            return user.get_username()
        if table is not None and table.game_id == account.game_id:
            return account.username
        return instance_name(account)

    def members(self, table):
        """Everyone in the game, GMs first, then by name."""
        memberships = Membership.objects.filter(game_id=table.game_id).select_related(
            "user__game_account"
        )
        order = {ROLE_GM: 0, ROLE_PLAYER: 1, ROLE_VIEWER: 2}
        members = [Member(m.user_id, member_name(m.user), m.role) for m in memberships]
        return sorted(members, key=lambda m: (order[m.role], m.name.lower(), m.user_id))

    def token_providers(self, table):
        """The game's actors (``api.documents.provider()``, SPEC §8.4) for a game whose
        system declares document types, else none."""
        if system_declares_documents(table.game):
            return [api.documents.provider()]
        return []

    def table_capabilities(self, table):
        """The default ones, and ``docs`` for a game whose system declares document types
        (SPEC §5.5): a plugin of kind ``system`` in the game's lock, named by
        ``Game.system``, with ``types`` other than ``plugin-state``."""
        capabilities = super().table_capabilities(table)
        if system_declares_documents(table.game):
            capabilities.add("docs")
        return capabilities

    def table_created(self, table, user):
        """A new table starts with the welcome notes (``games.welcome``)."""
        from taflor_server.standalone.games import welcome

        welcome.lay_out(table, user)

    def page_config(self, request, table):
        """The way back: a member to the table's game page, a visitor who
        watches a public game to their own games (the game page is for
        members only), an anonymous one nowhere. Members get the dice log's
        roll field (the core gives it to the GM and the players only), and
        in a game whose system has actors the "Characters" drawer, which
        lists them (``host.docs.characters``)."""
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return {}
        game = table.game
        if not Membership.objects.filter(game=game, user=user).exists():
            return {"identity": self.denied_links(request, table)}
        # The dice log's roll field (since 0.12.0): standalone games roll at
        # the table, so it is on.
        host = {"dice": {"roller": True}}
        if has_actors(game):
            host["docs"] = {"characters": True}
        return {
            "identity": {
                "backUrl": reverse("games:game", args=[game.key]),
                "backLabel": game.name,
            },
            "host": host,
        }

    def empty_hints(self, request, table, role):
        """How the GM fills the empty pickers, and a plain word for the players.

        The token picker and the character library point to the game's
        characters page, the prop picker to the props library of the management
        screens (an instance admin's only). The GM gets the game's page of the management screens, where
        the game's system is chosen, and an instance admin the plugins too."""
        user = getattr(request, "user", None)
        gm = role == ROLE_GM
        hints = {}
        token_ids = {provider.id for provider in self.token_providers(table)}
        library_ids = {provider.id for provider in self.library_providers(table)}
        if "characters" in token_ids | library_ids:
            # Only where the host lists the game's characters (CharactersHost).
            from taflor_server.standalone.characters.models import KIND, PROVIDER_ID

            characters = _link("characters:list", _("Characters"), table.game.key)
            if PROVIDER_ID in token_ids:
                if gm:
                    hint = _hint(
                        _(
                            "Tokens come from the game's characters. Create them on the "
                            "characters page, or drop a picture onto the table and keep it "
                            "as a character. A game system with actors of its own lists "
                            "them here too."
                        ),
                        characters,
                        _game_settings_link(table.game),
                        _plugins_link(user),
                    )
                else:
                    hint = _hint(
                        _(
                            "Tokens come from the game's characters. The game master "
                            "adds them."
                        )
                    )
                hints["tokens"] = hint
                hints["tokenKinds"] = {KIND: hint}
            if PROVIDER_ID in library_ids:
                text = _(
                    "Characters without a player show up here. Create them on the "
                    "characters page, or keep a picture on the table as a character."
                )
                hints["libraries"] = {
                    PROVIDER_ID: _hint(text, characters if gm else None)
                }
        if _may_add_props(user):
            hints["props"] = _hint(
                _("3D objects are models that an administrator adds to this server."),
                _link("manage:props", _("3D objects")),
            )
        elif gm:
            hints["props"] = _hint(
                _(
                    "3D objects are models that an administrator adds to this server. "
                    "Ask the administrator for some."
                )
            )
        return hints

    def denied_links(self, request, table):
        """Back to the visitor's own games, without naming this one."""
        return {"backUrl": reverse("games:home"), "backLabel": _("Your games")}

    def game_transfer(self):
        """Export and import both (§11.4): a standalone game has no links of a host's own."""
        return TRANSFER_BOTH

    def roll_log(self, table):
        """The core's roll log (``api.rolls.record_log``): every roll of the
        game, kept for the dice log."""
        return api.rolls.record_log()

    def led_game_ids(self, user):
        """The games ``user`` is a GM of (``Membership``)."""
        if user is None or not user.is_authenticated:
            return []
        return list(
            Membership.objects.filter(user=user, role=ROLE_GM).values_list(
                "game_id", flat=True
            )
        )

    def backup(self):
        """``taflor backup``: the database and the uploads in one archive. Its output says
        where it went; a failure raises ``CommandError``."""
        import io

        from django.core.management import call_command

        out = io.StringIO()
        call_command("backup", stdout=out)
        return out.getvalue().strip()

    def manage_create_game(self, request, name):
        """ "New game" on the management UI's Games screen: for an instance admin and for whoever
        may create games on the home page (``games.creators``). The creator leads the game.
        ``PermissionDenied`` for anyone else, ``ValidationError`` for a name that doesn't fit."""
        from django.core.exceptions import PermissionDenied
        from django.db import transaction

        from taflor_server.installs.policy import is_instance_admin
        from taflor_server.standalone.games.views import create_game, may_create_games

        user = request.user
        if not (is_instance_admin(user) or may_create_games(user)):
            raise PermissionDenied
        with transaction.atomic():
            game = create_game(name)
            Membership.objects.create(game=game, user=user, role=ROLE_GM)
        return game

    def new_game_url(self, request):
        """The games' own "New game" page, which asks for the system too: one way to start a
        game, from the home page and from the Games screen. None for a user who may not
        create games: the screen's own form then refuses them (``manage_create_game``)."""
        from taflor_server.standalone.games.views import may_create_games

        return reverse("games:new_game") if may_create_games(request.user) else None

    def game_url(self, request, game):
        """The game's page (``games:game``), for its members: an instance admin who isn't one
        gets no link, since that page answers 404 to them."""
        user = request.user
        if not (
            user.is_authenticated
            and Membership.objects.filter(game=game, user=user).exists()
        ):
            return None
        return reverse("games:game", args=[game.key])

    def may_import_game(self, user):
        """Who may create games here (``manage_create_game``) may import one."""
        from taflor_server.installs.policy import is_instance_admin
        from taflor_server.standalone.games.views import may_create_games

        return is_instance_admin(user) or may_create_games(user)

    def game_imported(self, game, user):
        """The importing user leads the new game."""
        Membership.objects.create(game=game, user=user, role=ROLE_GM)

    def health_checks(self):
        """The standalone checks of the setup wizard and ``taflor doctor`` (database,
        migrations, data directory, disk, Redis), and the core's channel layer check."""
        from taflor_server.manage import health
        from taflor_server.standalone import checks

        return [*checks.ALL, health.channel_layer]
