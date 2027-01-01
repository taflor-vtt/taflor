---
id: installing
summary: "Installing taflor_server in an existing Django project: apps, URLs, ASGI and Channels, static files, uploads, database, Redis, security settings, login and migrations."
kind: how-to
since: 0.6.0
applies_to: pre-release
---

# Adding Taflor to a Django project { #installing }

This page adds Taflor's tables to a Django project you already run, such as a campaign site with
its own accounts. Taflor then becomes one app of the project, with the app label `table`. Your
project stays the [host](../glossary.md#host): it decides who may open which table, through a
host class ([The host class](host-class.md)). The standalone server is such a project too, and its
settings in `taflor_server/standalone/settings.py` show every step below in working form.

## What the project needs { #needs }

- Python 3.14 and Django as `taflor-server` requires it.
- PostgreSQL. Taflor runs on no other database.
- An ASGI server, because the table talks over a WebSocket. Taflor itself serves with hypercorn.
- Redis, once the project runs in more than one process.

## Install the package { #package }

```sh
pip install "taflor-server[redis]==1.12.0"
```

Pin the exact version. [Versioning](versioning.md) says what a release may change, and
[Upgrading a host](upgrading.md) what to do on each one.

## Settings { #settings }

Add Channels and Taflor to the installed apps, and name your host class:

```python
INSTALLED_APPS = [
    # ... your apps and Django's
    "django.contrib.staticfiles",
    "channels",
    "taflor_server",
]

TABLE_HOST = "campaigns.table_host.CampaignHost"
```

Without `TABLE_HOST`, Taflor uses `DefaultHost`, which lets only superusers in, as game master.
The walkthrough covers writing the host class, starting at [The host class](host-class.md).

Taflor's bundled plugins come as static files through a finder of its own. Without it,
`manage.py check` reports `taflor_server.E001`:

```python
STATICFILES_FINDERS = [
    "django.contrib.staticfiles.finders.FileSystemFinder",
    "django.contrib.staticfiles.finders.AppDirectoriesFinder",
    "taflor_server.bundled.BundledPluginsFinder",
]
```

Installed plugins and game exports need a directory on the server:

```python
TABLE_DATA_DIR = BASE_DIR / "taflor-data"
```

Every other setting has a default. [Settings](../extending/reference/host.md#settings) lists them,
among them the upload limits and the table page's Content Security Policy.

## The channel layer and the cache { #channels }

The table's messages go through Channels. In one process the in-memory layer is enough. In more
than one, every process needs the same Redis, for the channel layer and for the cache:

```python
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
    }
}
```

## ASGI { #asgi }

The project's ASGI module routes HTTP to Django and the WebSocket to Taflor's consumer:

```python
import os

from django.core.asgi import get_asgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "campaigns.settings")
http_application = get_asgi_application()

from channels.auth import AuthMiddlewareStack
from channels.routing import ProtocolTypeRouter, URLRouter

from taflor_server import locks
from taflor_server.routing import websocket_urlpatterns

locks.warm_in_background()

application = ProtocolTypeRouter(
    {
        "http": http_application,
        "websocket": AuthMiddlewareStack(URLRouter(websocket_urlpatterns)),
    }
)
```

The socket's path is `ws/table/<id>/`. `locks.warm_in_background()` reads the installed plugins'
files once when the process starts, so the first table page doesn't wait for it. The project's
session must reach the socket, which `AuthMiddlewareStack` takes care of. If your project logs
people in another way, put your own middleware there.

## URLs { #urls }

Mount the table's pages under a path of your choice, and the management screens with the
namespace `manage`:

```python
from django.urls import include, path

urlpatterns = [
    # ... your URLs
    path("manage/", include("taflor_server.manage.urls")),
    path("table/", include("taflor_server.urls")),
]
```

The table page is then `/table/<id>/`. The URLs keep their namespace `table`, so
`reverse("table:detail", args=[table.pk])` finds it. A host can also serve the table page at an
address of its own
([The table page at a host address](../extending/reference/host.md#host-address)).

## Static files and uploads { #files }

Run `manage.py collectstatic` on every deploy, as for any Django app. The bundled plugins' files
come along through the finder above.

Taflor itself sends the text files of installed plugins compressed with gzip (since 1.9). For the
static files that is up to whatever serves them, such as your web server or WhiteNoise with its
`CompressedStaticFilesStorage`.

Uploads from the table go to `MEDIA_ROOT` and are read at `MEDIA_URL`. Serve them as you serve
your other uploads, with a web server or a storage service. Taflor checks every upload, and you
should still serve them with a policy that runs no script, as the standalone server does:

```text
Content-Security-Policy: default-src 'none'; sandbox
X-Content-Type-Options: nosniff
```

When static files or uploads come from another origin, such as a CDN, the table page's policy has
to allow it: `TABLE_STATIC_ORIGIN` and `TABLE_MEDIA_ORIGIN` name those origins.

## Login { #login }

Taflor has no login of its own in a host. A visitor who isn't logged in gets the table page's
access screen with a link to `LOGIN_URL` and a `next` parameter back to the table. Who may enter
is your host class's decision (`role_for`).

## Security settings { #security }

- `TABLE_TRUSTED_PROXIES`: the reverse proxies in front of the server, so that Taflor's limits
  per client count browsers, not the proxy.
- `CSRF_FAILURE_VIEW = "taflor_server.csrf.csrf_failure"` lets the table tell a stale CSRF token
  from other errors and reload for a new one. It is optional, but set it.
- `TABLE_CSP` keeps the table page's Content Security Policy enforced (the default). Route the
  logger `taflor_server.csp` into your logs to see violations.

## Migrations { #migrations }

```sh
python manage.py migrate
```

Taflor's tables are prefixed `table_`. A project that ran an earlier table app with the label
`table` adopts its tables with `manage.py taflor_adopt_tables` and `TABLE_ADOPTED_MIGRATIONS`
instead of creating them again ([Settings](../extending/reference/host.md#settings)).

## Scheduled commands { #scheduled }

The standalone server runs two commands at every start. A host runs them from its own scheduler:

- `manage.py taflor_plugins_preinstall` after `migrate` on each deploy: installs the plugins of the
  policy's `preinstalled` list that aren't installed yet.
- `manage.py taflor_audit_prune` daily: deletes audit log rows older than 365 days (`--days` sets
  another limit).

## Plugin installs { #plugins }

A host allows no installs until it says so. Without `TABLE_PLUGINS`, only the bundled plugins run,
nobody installs anything and no plugin with its own JavaScript loads. To allow installs, set
`TABLE_PLUGINS` to a dict in the shape of `taflor.toml`'s `[plugins]` and `[security]` tables:

```python
TABLE_PLUGINS = {
    "plugins": {
        "sources": ["bundled", "catalog"],
        "catalogs": ["https://plugins.example.org/index.json"],
        "gm_may_install": ["content"],
    },
}
```

[Plugins](../hosting/plugins.md) describes the sources, tiers and review.

## Check it { #check }

```sh
python manage.py check
```

reports missing settings with Taflor's own codes. Then create a game and a table, in the admin or
through `taflor_server.api` ([Server API](../extending/reference/server-api.md)), and open
`/table/<id>/` as a user your host lets in. [Testing a host](testing-a-host.md) shows how to keep it
working.
