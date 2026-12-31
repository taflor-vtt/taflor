"""Settings of the standalone Taflor project.

Everything an operator sets comes from the environment:

- ``DATABASE_NAME`` (default ``taflor``), ``DATABASE_USER``, ``DATABASE_PASSWORD``,
  ``DATABASE_HOST``, ``DATABASE_PORT``: PostgreSQL, the only database (SPEC §5.7). Left out,
  libpq's defaults apply (the local socket, the current user).
- ``SECRET_KEY``. Without it (and outside ``DEBUG``) Taflor generates one into ``secret-key`` in
  ``TABLE_DATA_DIR`` on the first start and reads it from there (``environment``).
- Secrets from files: ``SECRET_KEY``, ``DATABASE_PASSWORD``, ``REDIS_URL``, ``EMAIL_URL``,
  ``POLY_PIZZA_API_KEY`` and ``SKETCHFAB_API_TOKEN`` may each come from the file that the same
  name with ``_FILE`` names, such as ``SECRET_KEY_FILE=/run/secrets/taflor_secret_key``
  (``taflor_server.standalone.environment``).
- ``DEBUG`` (``true``/``false``, default false), ``ALLOWED_HOSTS`` (comma-separated).
- HTTPS: ``TABLE_BEHIND_PROXY`` (true when a TLS-terminating proxy sets ``X-Forwarded-Proto``
  and ``X-Forwarded-Host``), ``CSRF_TRUSTED_ORIGINS`` (comma-separated, e.g.
  ``https://table.example.org``), ``TABLE_SECURE_COOKIES`` (default: on unless ``DEBUG``),
  ``SECURE_SSL_REDIRECT`` (default false), ``SECURE_HSTS_SECONDS`` (default 0),
  ``SECURE_HSTS_INCLUDE_SUBDOMAINS`` and ``SECURE_HSTS_PRELOAD`` (default false).
- ``TABLE_TRUSTED_PROXIES`` (comma-separated addresses or networks, e.g. ``127.0.0.1,10.0.0.0/8``):
  the reverse proxies whose ``X-Forwarded-For`` names the client (``taflor_server.client_ip``).
  Empty (the default), the client is ``REMOTE_ADDR``: behind a proxy, that is the proxy for every
  browser, and per-client limits such as the CSP report limit become one shared limit. Name only
  the proxies' own addresses, never a network that clients sit in too: a client there could choose
  the address it is counted as. A bad entry stops the start.
- ``REDIS_URL``: the multi-process model (SPEC §2.2), Redis channel layer and cache. Without it
  the channel layer is in memory and the cache local, which only holds within one process.
- ``TABLE_DATA_DIR``: the data directory (SPEC §2.3); uploads go to its ``media/``. In a checkout
  it defaults to ``.data`` next to ``manage.py``. An installed package (pip) has no such place:
  the default would be inside the virtual environment, which an upgrade or a new one loses. So
  there it is required outside ``DEBUG``, and with ``DEBUG`` it defaults to ``taflor`` in the
  user's data directory (``$XDG_DATA_HOME``, else ``~/.local/share``). The image sets ``/data``.
- ``TABLE_MAX_UPLOAD_MB``: the largest file a table takes, in MiB, a whole number of 1 or more
  (default 50, ``taflor_server.conf``). A bad value stops the start.
- ``TABLE_HOST``: the dotted path of the ``TableHost`` implementation (SPEC §5.8), default the
  standalone host with characters (``taflor_server.standalone.characters.host.CharactersHost``,
  built on ``taflor_server.standalone.host.StandaloneHost``).
- The table page's Content Security Policy (SPEC §10.9, ``taflor_server.csp``): ``TABLE_CSP`` is
  ``enforce`` (the default: violations are blocked and reported), ``report-only`` (browsers
  report violations, nothing is blocked) or ``false`` (no policy). ``true`` means ``report-only``.
  ``TABLE_STATIC_ORIGIN`` and ``TABLE_MEDIA_ORIGIN`` (default the origins of an absolute
  ``STATIC_URL`` / ``MEDIA_URL``), ``TABLE_FRAMES_ORIGIN`` (the plugin frames' origin,
  ``frames_origin`` of §10.10; default ``/plugin-frames/`` on the table's host).
- ``TAFLOR_PLUGIN_BUNDLES``: whether the bundled plugins run their pre-built bundles
  (``plugins/<id>/_bundle/``, shipped by a release) where those are fresh. ``auto`` (the
  default) runs them unless ``DEBUG``, ``on`` with ``DEBUG`` too, ``off`` never: the plugins then
  run their source modules, which is slower to load and easier to debug. Without bundles where
  they are on, ``manage.py check`` warns (``taflor_server.W001``).
- ``EMAIL_URL``: the mail server for the password reset of instance accounts
  (``smtp://``, ``smtps://`` or ``console://``, ``taflor_server.standalone.mail``). Without it the
  instance sends no mail and offers no reset.
- ``TAFLOR_CONFIG``: the operator file, default ``taflor.toml`` in ``TABLE_DATA_DIR``
  (``taflor_server.standalone.operator``). It and env set instance settings, which the setup
  wizard and the management UI then show as locked.
"""

import os
import warnings
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

from taflor_server import conf
from taflor_server.standalone.environment import (
    env_value,
    env_whole_number,
    stored_secret_key,
)
from taflor_server.standalone.ext_install.lockfile import (
    settings_apps as extension_apps,
)
from taflor_server.standalone.mail import email_settings


def env_flag(name, default=False):
    value = os.environ.get(name)
    if value is None or value == "":
        return default
    if value.lower() in {"1", "true", "yes", "on"}:
        return True
    if value.lower() in {"0", "false", "no", "off"}:
        return False
    raise ImproperlyConfigured(f"{name} must be true or false, not {value!r}.")


def env_csp_mode(name):
    """``enforce`` (the default), ``report-only``, or False for ``false``. ``true`` means
    ``report-only``."""
    value = (os.environ.get(name) or "enforce").lower()
    if value in {"report-only", "enforce"}:
        return value
    try:
        return "report-only" if env_flag(name) else False
    except ImproperlyConfigured:
        raise ImproperlyConfigured(
            f"{name} must be report-only, enforce or false, not {os.environ[name]!r}."
        ) from None


def env_list(name, default=()):
    value = os.environ.get(name)
    if not value:
        return list(default)
    return [item.strip() for item in value.split(",") if item.strip()]


def default_data_dir(base_dir, *, debug, env):
    """``TABLE_DATA_DIR`` when the environment doesn't set it (see above): ``.data`` in a
    checkout, the user's data directory for an installed package with ``debug``, and otherwise
    ``ImproperlyConfigured``, since the package's own folder is no place for an instance's
    data. An installed package that still has the ``.data`` of 0.11 and earlier is refused with
    or without ``debug``, naming the folder to move."""
    if (base_dir / "manage.py").exists():
        return base_dir / ".data"
    legacy = base_dir / ".data"
    if legacy.is_dir():
        # Until 0.11 the default of an installed package: its data must move, not be left.
        raise ImproperlyConfigured(
            f"Until 0.11 Taflor kept its data in {legacy}, inside the Python environment. "
            "Move that folder out of it (for example to /var/lib/taflor/data), set "
            "TABLE_DATA_DIR to the new place and run taflor manage collectstatic again. A new "
            "virtual environment would lose the folder."
        )
    if not debug:
        raise ImproperlyConfigured(
            "Set TABLE_DATA_DIR to the data directory, such as /var/lib/taflor/data. Without it "
            "an installed Taflor would keep its uploads, backups and setup token inside the "
            "Python environment, which a new one loses."
        )
    return Path(env.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "taflor"


# server/, where manage.py is.
BASE_DIR = Path(__file__).resolve().parent.parent.parent

DEBUG = env_flag("DEBUG")

TABLE_DATA_DIR = Path(
    os.environ.get("TABLE_DATA_DIR")
    or default_data_dir(BASE_DIR, debug=DEBUG, env=os.environ)
)

SECRET_KEY = env_value("SECRET_KEY")
if not SECRET_KEY:
    SECRET_KEY = (
        "django-insecure-taflor-development-only"
        if DEBUG
        else stored_secret_key(TABLE_DATA_DIR)
    )

ALLOWED_HOSTS = env_list(
    "ALLOWED_HOSTS", ["localhost", "127.0.0.1", "[::1]"] if DEBUG else []
)

# HTTPS. Behind a proxy that terminates TLS, Django learns the scheme and host from its headers:
# without them the CSRF origin check rejects every login and websocket_url() hands out ws://.
# Trust those headers only behind such a proxy; clients could set them otherwise.
if env_flag("TABLE_BEHIND_PROXY"):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    USE_X_FORWARDED_HOST = True
CSRF_TRUSTED_ORIGINS = env_list("CSRF_TRUSTED_ORIGINS")
# A JSON request that fails the CSRF check gets {error, code: "csrf.failed"} (SPEC §6.9).
CSRF_FAILURE_VIEW = "taflor_server.csrf.csrf_failure"
# Cookies only over HTTPS, unless an instance is served over plain HTTP on purpose (a LAN).
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = env_flag("TABLE_SECURE_COOKIES", not DEBUG)
SECURE_SSL_REDIRECT = env_flag("SECURE_SSL_REDIRECT")
SECURE_HSTS_SECONDS = int(os.environ.get("SECURE_HSTS_SECONDS") or 0)
# Both bind every subdomain or every future visitor to HTTPS; only the operator can decide that.
SECURE_HSTS_INCLUDE_SUBDOMAINS = env_flag("SECURE_HSTS_INCLUDE_SUBDOMAINS")
SECURE_HSTS_PRELOAD = env_flag("SECURE_HSTS_PRELOAD")
SECURE_CONTENT_TYPE_NOSNIFF = True

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "channels",
    # The core (app label "table").
    "taflor_server",
    # The standalone host's own models (app label "taflor_standalone"): memberships, invites,
    # game accounts, instance settings. A preconfigured host installs only the core.
    "taflor_server.standalone",
    # The example of every host seam: characters as token sources (CharactersHost).
    "taflor_server.standalone.characters",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # The static files (STATIC_ROOT after collectstatic), served by the process itself.
    "taflor_server.standalone.static.StaticFilesMiddleware",
    # Until the setup wizard has finished, every page leads to it (SPEC §2.4).
    "taflor_server.standalone.setup.middleware.SetupMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    # The browser's language, else the instance's (``instance.language``).
    "taflor_server.standalone.language.InstanceLocaleMiddleware",
    # The instance's time zone for the times on the pages (``instance.time_zone``).
    "taflor_server.standalone.time_zone.TimeZoneMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Game accounts stay inside their game (SPEC §4.1).
    "taflor_server.standalone.accounts.middleware.GameAccountMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "taflor_server.standalone.urls"
ASGI_APPLICATION = "taflor_server.standalone.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.template.context_processors.i18n",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                # ``password_url`` for the page headers.
                "taflor_server.standalone.accounts.context.password_page",
            ],
        },
    },
]

# PostgreSQL only, in every mode (SPEC §5.7, OD-2).
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("DATABASE_NAME") or "taflor",
        "USER": os.environ.get("DATABASE_USER", ""),
        "PASSWORD": env_value("DATABASE_PASSWORD"),
        "HOST": os.environ.get("DATABASE_HOST", ""),
        "PORT": os.environ.get("DATABASE_PORT", ""),
        # ASGI: no persistent connections (Django docs).
        "CONN_MAX_AGE": 0,
    }
}
# The table's primary keys stay 32-bit, as in the schema Taflor was cut from.
DEFAULT_AUTO_FIELD = "django.db.models.AutoField"

REDIS_URL = env_value("REDIS_URL")
if REDIS_URL:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {"hosts": [REDIS_URL]},
        }
    }
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
            "KEY_PREFIX": "taflor",
        }
    }
else:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# The TableHost implementation (SPEC §5.8): the standalone host, roles from game membership.
TABLE_HOST = (
    os.environ.get("TABLE_HOST")
    or "taflor_server.standalone.characters.host.CharactersHost"
)

# The characters app's host plugin, its token overlays (standalone/characters/table_plugins/,
# docs/integrating/host-plugins.md).
TABLE_HOST_PLUGIN_DIRS = [
    Path(__file__).resolve().parent / "characters" / "table_plugins"
]

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
    },
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "login"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"
# Instance accounts by password; game accounts only on their game's login page; the OIDC
# logins through their callback (SPEC §4.2).
AUTHENTICATION_BACKENDS = [
    "taflor_server.standalone.accounts.backends.InstanceAccountBackend",
    "taflor_server.standalone.accounts.backends.GameAccountBackend",
    "taflor_server.standalone.accounts.backends.OidcBackend",
]

LANGUAGE_CODE = "en"
LANGUAGES = [("en", "English"), ("de", "Deutsch")]
# Dates and times: one family per language (taflor_server/formats).
FORMAT_MODULE_PATH = ["taflor_server.formats"]
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

# The operator file (SPEC §2.1): taflor.toml in TABLE_DATA_DIR unless TAFLOR_CONFIG names one.
TAFLOR_CONFIG = os.environ.get("TAFLOR_CONFIG", "")

# The server extensions (SPEC §9.5): those [extensions] enabled of taflor.toml names, then those
# extensions.lock has from `taflor extension install`, unless safe mode leaves the latter out
# (§10.11). Their venv in TABLE_DATA_DIR/extensions/ goes last on sys.path.
EXTENSION_APPS = extension_apps(
    TABLE_DATA_DIR, TAFLOR_CONFIG or TABLE_DATA_DIR / "taflor.toml"
)
INSTALLED_APPS += EXTENSION_APPS

# Mail, only for the password reset of instance accounts (taflor_server.standalone.mail).
EMAIL_URL = env_value("EMAIL_URL")
globals().update(email_settings(EMAIL_URL))

STATIC_URL = os.environ.get("STATIC_URL", "static/")
STATIC_ROOT = Path(os.environ.get("STATIC_ROOT") or TABLE_DATA_DIR / "static")
# whitenoise serves STATIC_ROOT, which the image fills at build time. A checkout without
# collectstatic (development, tests) has none: there runserver and the ASGI handler of DEBUG serve
# the static files, and whitenoise's warning about the missing folder is noise.
warnings.filterwarnings("ignore", r"No directory at: ", UserWarning)
# collectstatic writes a gzip copy next to each file that gets smaller by it.
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
# Django's finders, plus the bundled table plugins (taflor_server/plugins/, served as
# table/plugins/<id>/...). A host lists the third one too.
STATICFILES_FINDERS = [
    "django.contrib.staticfiles.finders.FileSystemFinder",
    "django.contrib.staticfiles.finders.AppDirectoriesFinder",
    "taflor_server.bundled.BundledPluginsFinder",
]
MEDIA_URL = os.environ.get("MEDIA_URL", "/media/")
MEDIA_ROOT = Path(os.environ.get("MEDIA_ROOT") or TABLE_DATA_DIR / "media")

# The table page's Content Security Policy: "report-only", "enforce" or False (taflor_server.csp).
TABLE_CSP = env_csp_mode("TABLE_CSP")
TABLE_STATIC_ORIGIN = os.environ.get("TABLE_STATIC_ORIGIN", "")
TABLE_MEDIA_ORIGIN = os.environ.get("TABLE_MEDIA_ORIGIN", "")
TABLE_FRAMES_ORIGIN = os.environ.get("TABLE_FRAMES_ORIGIN", "")
# The install policy (SPEC §10.10, taflor_server.installs.policy): env, taflor.toml and its
# preset, the database, then §10.10's standalone defaults (taflor_server.standalone.operator).
TABLE_PLUGINS = "taflor_server.standalone.operator.plugin_policy"
# The game import's limits (SPEC §11.4, taflor_server.transfer.limits): env and taflor.toml's
# [import], then the defaults.
TABLE_IMPORT = "taflor_server.standalone.operator.import_limits"
# The bundled plugins' pre-built bundles: "auto", "on" or "off" (taflor_server.bundled).
TAFLOR_PLUGIN_BUNDLES = os.environ.get("TAFLOR_PLUGIN_BUNDLES", "auto")
# Reverse proxies whose X-Forwarded-For names the client (taflor_server.client_ip).
TABLE_TRUSTED_PROXIES = [
    proxy.strip()
    for proxy in os.environ.get("TABLE_TRUSTED_PROXIES", "").split(",")
    if proxy.strip()
]

# The largest file a table takes, in MiB. The image limits (TABLE_MAX_IMAGE_PX,
# TABLE_MAX_IMAGE_PIXELS) and the prop import's TABLE_PROP_MAX_MB keep the defaults of
# taflor_server.conf.
TABLE_MAX_UPLOAD_MB = env_whole_number(
    "TABLE_MAX_UPLOAD_MB", conf.DEFAULTS["TABLE_MAX_UPLOAD_MB"]
)
# Importing 3D props from free sites in the admin (taflor_server.prop_import).
# Poly Haven needs no key; without a key the other sites are not offered.
POLY_PIZZA_API_KEY = env_value("POLY_PIZZA_API_KEY")
SKETCHFAB_API_TOKEN = env_value("SKETCHFAB_API_TOKEN")

TEST_RUNNER = "taflor_server.testing.runner.TaflorTestRunner"

# Django's defaults print request warnings and errors (4xx/5xx) only with DEBUG; send them to
# the console without DEBUG too.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "require_debug_false": {"()": "django.utils.log.RequireDebugFalse"},
        "require_debug_true": {"()": "django.utils.log.RequireDebugTrue"},
    },
    # Configuring the "django" logger resets its children, so the "django.server" parts of
    # Django's DEFAULT_LOGGING are repeated here.
    "formatters": {
        "django.server": {
            "()": "django.utils.log.ServerFormatter",
            "format": "[{server_time}] {message}",
            "style": "{",
        }
    },
    "handlers": {
        "console": {
            "level": "INFO",
            "filters": ["require_debug_true"],
            "class": "logging.StreamHandler",
        },
        "django.server": {
            "level": "INFO",
            "class": "logging.StreamHandler",
            "formatter": "django.server",
        },
        "request_console": {
            "class": "logging.StreamHandler",
            "filters": ["require_debug_false"],
        },
    },
    "loggers": {
        "django": {"handlers": ["console"], "level": "INFO"},
        "django.server": {
            "handlers": ["django.server"],
            "level": "INFO",
            "propagate": False,
        },
        "django.request": {"handlers": ["request_console"], "level": "WARNING"},
    },
}
