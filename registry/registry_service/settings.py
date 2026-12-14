"""Settings of the submission service, all from the environment (README.md lists them).

Taflor's server package is installed for its install validator and its safe fetch. Its Django
app has to be in INSTALLED_APPS for that, since the validator imports the app's models, but none
of its tables are created here (MIGRATION_MODULES).
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

SERVICE = Path(__file__).resolve().parent.parent


def env(name, default=None):
    return os.environ.get(f"REGISTRY_{name}", default)


def env_bool(name, default=False):
    value = env(name)
    return default if value is None else value.strip().lower() in ("1", "true", "yes", "on")


def env_list(name, default=""):
    return [item.strip() for item in env(name, default).split(",") if item.strip()]


DEBUG = env_bool("DEBUG")
SECRET_KEY = env("SECRET_KEY") or ("dev-only-not-secret" if DEBUG else None)
if not SECRET_KEY:
    raise ImproperlyConfigured("REGISTRY_SECRET_KEY is not set")
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1" if DEBUG else "taflor.org")
# The service's public address, for the links in its mails.
BASE_URL = env("BASE_URL", "https://taflor.org").rstrip("/")
CSRF_TRUSTED_ORIGINS = [BASE_URL]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "submissions",
    # The validator and the fetch (above).
    "taflor_server",
]
MIGRATION_MODULES = {"table": None}
DATABASE_ROUTERS = ["registry_service.routers.NoTableModels"]
# The service serves no table: the server app's own checks of its table don't apply, the bundled
# plugins' finder (E001) and their bundles (W001) among them. The image installs taflor-server
# from this checkout's sources, which have no bundles.
SILENCED_SYSTEM_CHECKS = ["models.W047", "taflor_server.E001", "taflor_server.W001"]
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "registry_service.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "django.template.context_processors.i18n",
            ]
        },
    }
]

if env("DB_HOST"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "HOST": env("DB_HOST"),
            "PORT": env("DB_PORT", "5432"),
            "NAME": env("DB_NAME", "taflor_registry"),
            "USER": env("DB_USER", "taflor_registry"),
            "PASSWORD": env("DB_PASSWORD", ""),
        }
    }
else:
    DB_PATH = Path(env("DB_PATH", str(SERVICE / "data" / "service.sqlite3")))
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": str(DB_PATH)}}

LANGUAGE_CODE = "en"
LANGUAGES = [("en", "English"), ("de", "Deutsch")]
LOCALE_PATHS = [SERVICE / "locale"]
USE_I18N = True
USE_TZ = True
TIME_ZONE = "UTC"

# Served below /registry/ on taflor.org, next to the static index and mirror.
STATIC_URL = "/registry/static/"
STATIC_ROOT = env("STATIC_ROOT", str(SERVICE / "data" / "static"))
# Only the service's own files: the server app's static files are the table's.
STATICFILES_FINDERS = ["django.contrib.staticfiles.finders.FileSystemFinder"]
STATICFILES_DIRS = [SERVICE / "submissions" / "static"]
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
LOGIN_URL = "review-login"
LOGIN_REDIRECT_URL = "review-queue"
LOGOUT_REDIRECT_URL = "review-login"

SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_PATH = "/registry/"
SESSION_COOKIE_NAME = "registry_session"
CSRF_COOKIE_NAME = "registry_csrf"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
# nginx terminates TLS (README.md, Deployment): the service publishes no port of its own.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

# Mail: the confirmation link, decisions, and a note to the maintainers for each new item in
# the queue.
if env("EMAIL_HOST"):
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
    EMAIL_HOST = env("EMAIL_HOST")
    EMAIL_PORT = int(env("EMAIL_PORT", "587"))
    EMAIL_HOST_USER = env("EMAIL_USER", "")
    EMAIL_HOST_PASSWORD = env("EMAIL_PASSWORD", "")
    EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
    EMAIL_TIMEOUT = 20
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
DEFAULT_FROM_EMAIL = env("EMAIL_FROM", "Taflor registry <registry@taflor.org>")
MAINTAINER_EMAILS = env_list("MAINTAINER_EMAILS")

# The form's limits (submissions.limits): all submissions in an hour, from everyone together,
# and confirmation mails to one mailbox in a day. Each submission sends a mail, so the hourly cap
# also guards the sender's reputation.
SUBMISSIONS_PER_HOUR = int(env("SUBMISSIONS_PER_HOUR", "20"))
MAILS_PER_ADDRESS = int(env("MAILS_PER_ADDRESS", "3"))
CONFIRM_HOURS = int(env("CONFIRM_HOURS", "48"))
MAX_ARCHIVE_BYTES = 20_000_000
# A wheel's files for the file list and the diff: beyond these it is too large to list.
MAX_UNPACKED_BYTES = 100_000_000
MAX_ENTRIES = 2_000
# How often the checks may start on one submission before it goes to the queue with an error.
MAX_CHECK_ATTEMPTS = 3
# Days after the decision until the submitter's address, note and mailbox hash are blanked.
KEEP_DAYS = int(env("KEEP_DAYS", "30"))
# Failed logins in LOGIN_WINDOW_MINUTES before the login answers 429 (submissions.limits): per
# user name, or per browser with a device cookie for the name, and for all attempts without one.
LOGIN_FAILURES = 10
LOGIN_GLOBAL_FAILURES = int(env("LOGIN_GLOBAL_FAILURES", "100"))
LOGIN_WINDOW_MINUTES = 15
# How long a browser stays known after a maintainer's login there.
DEVICE_DAYS = 180

# The clone that Accept commits to and pushes from: the queue repository's branch pending, with
# taflor/registry's main merged in (README.md, "The queue"). The service resets it to the remote
# branch before every change, so nobody edits it by hand.
REPO = env("REPO", str(SERVICE / "data" / "registry"))
GIT_REMOTE = env("GIT_REMOTE", "origin")
GIT_BRANCH = env("GIT_BRANCH", "pending")
# Where main comes from: taflor/registry's URL when the queue is a repository of its own, empty
# when pending is a branch of the same repository (GIT_REMOTE).
GIT_UPSTREAM = env("GIT_UPSTREAM", "")
GIT_UPSTREAM_BRANCH = env("GIT_UPSTREAM_BRANCH", "main")
# The deploy key (write access to the queue repository only) and the host key it may talk to.
GIT_SSH_KEY = env("GIT_SSH_KEY", "")
GIT_KNOWN_HOSTS = env("GIT_KNOWN_HOSTS", "")
# Who commits the automatic acceptances of the update polling.
GIT_BOT_NAME = env("GIT_BOT_NAME", "Taflor registry")
GIT_BOT_EMAIL = env("GIT_BOT_EMAIL", "registry@taflor.org")
# Where the mirror keeps the previous versions, for the review's diff.
MIRROR_URL = env("MIRROR_URL", "https://taflor.org/registry/files").rstrip("/")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}
