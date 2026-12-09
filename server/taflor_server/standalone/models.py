"""The standalone host's models (SPEC §4.1, §4.5, §2.1).

- ``Membership``: who belongs to a game, with which role. The standalone host
  derives a user's role at a table from it (§4.3).
- ``Invite``: a link with a random, revocable token, a role, an expiry and a
  use count (§4.5). Only the token's SHA-256 digest is stored.
- ``GameAccount``: a user made for one game, with a username that holds only
  there (§4.1). Its ``User.username`` is synthesized and never shown.
- ``InstanceSetting``: a value the setup wizard or the management UI stored
  (§2.1). Read it with ``instance_setting``, where env and the operator file
  come first (``taflor_server.standalone.operator``).
- ``UserSession``: the sessions a user logged in with (§11.1), so "end all
  sessions" finds them without decoding every session row.
- ``ExternalIdentity``: a login of an OIDC provider, ``(issuer, subject)``,
  that belongs to a user (§4.1, §4.2).
"""

import hashlib
import logging
import secrets
import unicodedata

from django.conf import settings
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import IntegrityError, models, transaction
from django.db.models import CharField, F, Q, Value
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from taflor_server.models import TimestampedModel
from taflor_server.standalone import operator
from taflor_server.standalone.operator import instance_setting_env  # noqa: F401

logger = logging.getLogger(__name__)

ROLE_GM = "gm"
ROLE_PLAYER = "player"
ROLE_VIEWER = "viewer"


class Membership(TimestampedModel):
    """``user`` belongs to ``game`` as ``role`` (§4.5): one row per user and game."""

    class Role(models.TextChoices):
        GM = ROLE_GM, _("Game master")
        PLAYER = ROLE_PLAYER, _("Player")
        VIEWER = ROLE_VIEWER, _("Viewer")

    game = models.ForeignKey(
        "table.Game",
        on_delete=models.CASCADE,
        related_name="memberships",
        verbose_name=_("game"),
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="game_memberships",
        verbose_name=_("user"),
    )
    role = models.CharField(
        _("role"), max_length=8, choices=Role.choices, default=Role.PLAYER
    )

    class Meta:
        verbose_name = _("membership")
        verbose_name_plural = _("memberships")
        constraints = [
            models.UniqueConstraint(
                fields=["game", "user"], name="taflor_membership_once_per_game"
            ),
            models.CheckConstraint(
                condition=Q(role__in=[ROLE_GM, ROLE_PLAYER, ROLE_VIEWER]),
                name="taflor_membership_role_known",
            ),
        ]

    def __str__(self):
        return f"{self.user} ({self.role}) in {self.game}"


# 32 random bytes, as URL-safe base64 (43 characters).
INVITE_TOKEN_BYTES = 32


def invite_digest(token):
    """The SHA-256 hex digest an invite stores in place of its ``token``."""
    return hashlib.sha256(token.encode()).hexdigest()


class InviteQuerySet(models.QuerySet):
    def for_token(self, token):
        """The invite of ``token`` (the text from its link), or None. It may
        no longer work: check ``usable``."""
        if not isinstance(token, str) or not token:
            return None
        return self.filter(token_digest=invite_digest(token)).first()


class Invite(TimestampedModel):
    """A link that makes its follower a member of ``game`` as ``role`` (§4.5).

    The token isn't derived from any field: ``Invite.create`` draws it, hands
    it out once, and stores only its digest. An invite works until it is
    revoked, expires or has been used ``max_uses`` times (no limit if None).
    """

    class Role(models.TextChoices):
        PLAYER = ROLE_PLAYER, _("Player")
        VIEWER = ROLE_VIEWER, _("Viewer")

    game = models.ForeignKey(
        "table.Game",
        on_delete=models.CASCADE,
        related_name="invites",
        verbose_name=_("game"),
    )
    token_digest = models.CharField(
        _("token digest"), max_length=64, unique=True, editable=False
    )
    role = models.CharField(
        _("role"), max_length=8, choices=Role.choices, default=Role.PLAYER
    )
    expires_at = models.DateTimeField(_("expires at"), null=True, blank=True)
    max_uses = models.PositiveIntegerField(_("maximum uses"), null=True, blank=True)
    uses = models.PositiveIntegerField(_("uses"), default=0, editable=False)
    revoked_at = models.DateTimeField(_("revoked at"), null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("created by"),
    )

    objects = InviteQuerySet.as_manager()

    class Meta:
        ordering = ("-created_at",)
        verbose_name = _("invite")
        verbose_name_plural = _("invites")
        constraints = [
            models.CheckConstraint(
                condition=Q(role__in=[ROLE_PLAYER, ROLE_VIEWER]),
                name="taflor_invite_role_known",
            ),
            models.CheckConstraint(
                condition=Q(max_uses__isnull=True) | Q(max_uses__gte=1),
                name="taflor_invite_max_uses_positive",
            ),
            models.CheckConstraint(
                condition=Q(max_uses__isnull=True) | Q(uses__lte=F("max_uses")),
                name="taflor_invite_uses_within_max",
            ),
            models.CheckConstraint(
                condition=Q(token_digest__regex=r"^[0-9a-f]{64}$"),
                name="taflor_invite_digest_hex",
            ),
        ]

    def __str__(self):
        return f"{self.game} ({self.role})"

    @classmethod
    def create(
        cls, game, *, role=ROLE_PLAYER, expires_at=None, max_uses=None, created_by=None
    ):
        """A new invite and its token: ``(invite, token)``. The token is in
        the link and nowhere else, so this is the only time it is known."""
        token = secrets.token_urlsafe(INVITE_TOKEN_BYTES)
        invite = cls.objects.create(
            game=game,
            token_digest=invite_digest(token),
            role=role,
            expires_at=expires_at,
            max_uses=max_uses,
            created_by=created_by,
        )
        return invite, token

    def usable(self, now=None):
        """Whether following the invite still works: not revoked, not
        expired, not used up."""
        now = now or timezone.now()
        return (
            self.revoked_at is None
            and (self.expires_at is None or self.expires_at > now)
            and (self.max_uses is None or self.uses < self.max_uses)
        )


GAME_ACCOUNT_USERNAME_MAX = 64


def game_account_user_name(game_id, username):
    """The ``User.username`` of a game account: ``ga+<game pk>+<username>``,
    unique per instance and never shown (§4.1)."""
    return f"ga+{game_id}+{username}"


def normalize_game_username(username):
    """``username`` in NFKC, as Django normalizes ``User.username``
    (``AbstractBaseUser.normalize_username``): look-alikes such as the long s
    (``ſ``) or the ligature ``ﬁ`` become ``s`` and ``fi``."""
    return (
        unicodedata.normalize("NFKC", username)
        if isinstance(username, str)
        else username
    )


class GameAccountQuerySet(models.QuerySet):
    def of(self, game, username):
        """``game``'s account named ``username`` (case ignored), or None.

        Folded as the unique constraint folds (NFKC, then ``LOWER``), so it
        finds exactly the account the constraint keeps unique, through its
        index. ``__iexact`` would compare ``UPPER``, which folds other
        characters than ``LOWER``."""
        if not isinstance(username, str):
            return None
        name = Value(normalize_game_username(username), output_field=CharField())
        return (
            self.alias(folded=Lower("username"))
            .filter(game=game, folded=Lower(name))
            .select_related("user")
            .first()
        )


class GameAccount(TimestampedModel):
    """A user made for one game (§4.1): ``username`` and its password hold
    only there. People see ``username``; ``user.username`` is synthesized."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="game_account",
        verbose_name=_("user"),
    )
    game = models.ForeignKey(
        "table.Game",
        on_delete=models.CASCADE,
        related_name="game_accounts",
        verbose_name=_("game"),
    )
    username = models.CharField(
        _("username"),
        max_length=GAME_ACCOUNT_USERNAME_MAX,
        validators=[UnicodeUsernameValidator()],
        help_text=_("Letters, digits and @ . + - _ only, at most 64 characters."),
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        verbose_name=_("created by"),
    )

    objects = GameAccountQuerySet.as_manager()

    class Meta:
        ordering = ("game", "username")
        verbose_name = _("game account")
        verbose_name_plural = _("game accounts")
        constraints = [
            # Unique per game, case ignored: "Anna" and "anna" would be two
            # people nobody can tell apart.
            models.UniqueConstraint(
                Lower("username"), "game", name="taflor_game_account_username_unique"
            ),
            models.CheckConstraint(
                condition=~Q(username=""), name="taflor_game_account_username_set"
            ),
        ]

    def __str__(self):
        return f"{self.username} ({self.game})"

    def clean(self):
        self.username = normalize_game_username(self.username)

    @classmethod
    def create_account(cls, game, username, password, *, created_by=None):
        """A new game account of ``game``: its user (never staff or superuser,
        with the synthesized name and ``password``) and its row. The username
        is stored in NFKC (``normalize_game_username``). Raises
        ``ValidationError`` for a username that breaks the rules or is taken
        in the game, and for a password the validators refuse
        (``AUTH_PASSWORD_VALIDATORS``, SPEC §4.2)."""
        account = cls(
            game=game, username=normalize_game_username(username), created_by=created_by
        )
        taken = ValidationError({"username": _("This name is taken in this game.")})
        # Before full_clean: its check of the unique constraint (an
        # expression, so on no field) would say only "constraint violated".
        if isinstance(account.username, str) and cls.objects.of(game, account.username):
            raise taken
        account.full_clean(exclude=["user"])
        user_name = game_account_user_name(game.pk, account.username)
        User = get_user_model()
        # An instance account may hold the synthesized name already (an admin
        # can make any name).
        if User.objects.filter(username=user_name).exists():
            raise taken
        user = User(username=user_name, is_staff=False, is_superuser=False)
        _validate_password(password, user)
        try:
            with transaction.atomic():
                user.set_password(password)
                user.save()
                account.user = user
                account.save()
        except IntegrityError:
            # Someone took the name between the checks and the insert.
            raise taken from None
        return account

    def set_password(self, password):
        """Give the account ``password`` (a GM resetting it, say), after the
        password validators; ``ValidationError`` if they refuse it."""
        _validate_password(password, self.user)
        self.user.set_password(password)
        self.user.save(update_fields=["password"])


def keep_game_account_name(sender, instance, update_fields=None, **kwargs):
    """``pre_save`` of the user model: a game account's user keeps its
    synthesized name, whatever an admin types. The backends and the
    middleware tell game accounts by that ``ga+`` name without a query, so a
    renamed one would escape them (review-M1-4). Saves that leave the name
    out (``last_login``, ``password``) cost nothing, the rest one query."""
    if instance.pk is None:
        return
    if update_fields is not None and "username" not in update_fields:
        return
    account = (
        GameAccount.objects.filter(user_id=instance.pk)
        .values_list("game_id", "username")
        .first()
    )
    if account is not None:
        instance.username = game_account_user_name(*account)


def _validate_password(password, user):
    """The password validators on ``password``, as ``ValidationError`` on
    ``password``. The similarity check splits the synthesized name at its
    ``+``, so it compares the name people see too."""
    try:
        password_validation.validate_password(password, user)
    except ValidationError as error:
        raise ValidationError({"password": error.messages}) from None


# A dotted key: "setup.completed_at", "instance.name".
INSTANCE_SETTING_KEY_RE = r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$"


class InstanceSetting(models.Model):
    """A value the setup wizard or the management UI stored (§2.1). Env and
    the operator file override it: read it with ``instance_setting``."""

    key = models.CharField(
        _("key"),
        max_length=100,
        primary_key=True,
        validators=[RegexValidator(INSTANCE_SETTING_KEY_RE)],
    )
    value = models.JSONField(_("value"), null=True, blank=True)
    modified_at = models.DateTimeField(_("modified at"), auto_now=True)

    class Meta:
        ordering = ("key",)
        verbose_name = _("instance setting")
        verbose_name_plural = _("instance settings")
        constraints = [
            models.CheckConstraint(
                condition=Q(key__regex=INSTANCE_SETTING_KEY_RE),
                name="taflor_instance_setting_key_dotted",
            ),
        ]

    def __str__(self):
        return self.key


def instance_setting(key, default=None):
    """The instance setting ``key`` (SPEC §2.1): from env if set there, else from the operator
    file ``taflor.toml`` or its preset, else the value stored in the database, else ``default``.

    Env and the file count only for the keys of ``operator.KEYS``, each read by its type, so
    ``TAFLOR_INSTANCE_NAME=Nordlicht`` needs no quotes and ``TAFLOR_INSTANCE_NAME=2026`` stays
    text (``taflor_server.standalone.operator``)."""
    return instance_settings({key: default})[key]


def instance_settings(defaults):
    """``instance_setting`` for every key of ``defaults`` (``{key: default}``), with one
    query for the keys env and the file leave to the database."""
    values, stored = {}, []
    for key in defaults:
        found = operator.from_env(key) or operator.from_file(key)
        if found is not None:
            values[key] = found[0]
        elif key in operator.KEYS and operator.KEYS[key].file_only:
            values[key] = defaults[key]
        else:
            stored.append(key)
    if stored:
        rows = dict(
            InstanceSetting.objects.filter(key__in=stored).values_list("key", "value")
        )
        for key in stored:
            values[key] = rows[key] if key in rows else defaults[key]
    return values


def instance_setting_lock(key):
    """Who set ``key`` so the UI must show it as locked (§2.1): the variable's name for env,
    ``"taflor.toml"`` or ``"preset <name>"`` for the operator file, else None."""
    found = operator.from_env(key)
    if found is not None:
        return found[1]
    found = operator.from_file(key)
    if found is not None:
        return found[1]
    return None


def instance_setting_locked(key):
    """Whether env or the operator file sets ``key``, so the UI must show it as locked (§2.1)."""
    return instance_setting_lock(key) is not None


class UserSession(models.Model):
    """A session ``user`` logged in with: its key, written at login
    (``accounts.sessions``). The management UI's "end all sessions" deletes the
    sessions it lists, so it never decodes every session row (§11.1). A row may
    outlive its session (a logout, an expiry): ending it again costs nothing,
    and a login drops the user's rows older than ``SESSION_COOKIE_AGE``."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="+",
        verbose_name=_("user"),
    )
    # Django's own session table keeps keys of at most 40 characters.
    session_key = models.CharField(_("session key"), max_length=40, unique=True)
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)

    class Meta:
        verbose_name = _("user session")
        verbose_name_plural = _("user sessions")

    def __str__(self):
        return f"{self.user} ({self.created_at:%Y-%m-%d})"


class ExternalIdentity(models.Model):
    """A login at an OIDC provider that belongs to ``user`` (§4.1, §4.2): the provider's
    ``issuer`` and the ``subject`` it names the person by (the ID token's ``iss`` and ``sub``).
    One identity belongs to one user, a user may have several, and a game account has none.
    ``provider`` is the name of the ``oidc:<name>`` method it came from, for the screens."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="external_identities",
        verbose_name=_("user"),
    )
    issuer = models.CharField(_("issuer"), max_length=255)
    subject = models.CharField(_("subject"), max_length=255)
    provider = models.CharField(_("provider"), max_length=40)
    created_at = models.DateTimeField(_("created at"), auto_now_add=True)
    last_login_at = models.DateTimeField(_("last login"), null=True, blank=True)

    class Meta:
        verbose_name = _("external identity")
        verbose_name_plural = _("external identities")
        constraints = [
            models.UniqueConstraint(
                fields=["issuer", "subject"], name="taflor_external_identity_unique"
            ),
        ]

    def __str__(self):
        return f"{self.provider}: {self.subject}"
