---
id: table-documents
summary: Serving a table and its objects as Markdown documents to a host's MCP server or another agent tool, with api.docs.
kind: how-to
since: 0.6.0
applies_to: pre-release
---

# Table documents { #table-documents }

`api.docs` turns a table into Markdown documents: one for the table with its settings and grid,
one listing its objects, and one per object. A host that runs an MCP server, or another tool for
AI agents, mounts them in its own document tree. An agent then reads a table, places tokens,
writes GM info or rolls a die by reading and writing these documents, under the game master's
name and with the same checks as the table itself.

Only the table's [game master](../glossary.md#game-master) reads and writes them. A player or a viewer gets
`PermissionDenied`, anyone else `Http404`.

This page builds the mounting step by step. [Table documents](../extending/reference/server-api.md#docs)
in the server API lists every name with its contract.

## The three documents { #documents }

| path | document | writing it |
|---|---|---|
| `tables/<id>.md` | the table: settings, grid, an overview of the objects | changes the settings |
| `tables/<id>/objects/index.md` | every object by kind, and how to create each kind | creates an object |
| `tables/<id>/objects/<uuid>.md` | one object with its data | changes the object. Deleting it removes the object |

A document is a class. The host builds it with a context that has a `user`, plus the route's
arguments, and calls `read()`, `write(fields)` or `delete()`. It raises only Django's `Http404`,
`PermissionDenied` and `ValidationError`, which the host's tool turns into its own errors.

## Mount them { #mount }

`api.docs.urlpatterns` holds the three routes. Put them into the host's document router, next to
its own documents, and resolve a path against it:

```python
# campaigns/documents.py
from types import SimpleNamespace

from django.urls import path, resolve

from taflor_server import api

from .docs import CampaignDoc

urlpatterns = [
    path("campaigns/<slug:slug>.md", CampaignDoc, name="campaign"),
    *api.docs.urlpatterns,
]


def read(user, doc_path):
    match = resolve(f"/{doc_path}", urlconf="campaigns.documents")
    return match.func(SimpleNamespace(user=user), **match.kwargs).read()


def write(user, doc_path, fields):
    match = resolve(f"/{doc_path}", urlconf="campaigns.documents")
    return match.func(SimpleNamespace(user=user), **match.kwargs).write(fields)
```

`write` returns the path the answer names, for example the new object's document after a write to
the object list. The host's MCP tools `read` and `write` then call these two functions.

## Link them to the host's records { #doc-host }

A `DocHost` adds what only the host knows: links from the table to its campaign, the owner line,
absolute URLs and what to do instead of writing a map. Set it once, in an app's `ready()`:

```python
from taflor_server import api


class CampaignDocHost(api.docs.DefaultDocHost):
    def table_frontmatter(self, table, ctx):
        campaign = table.game.campaign
        return {"campaign": f"/campaigns/{campaign.slug}.md"}

    def table_owner(self, table):
        return f"campaign {table.game.campaign.name}"

    def absolute_url(self, url):
        return f"https://campaigns.example.org{url}"


class CampaignsConfig(AppConfig):
    def ready(self):
        api.docs.set_host(CampaignDocHost())
```

## Teach them a kind { #kinds }

The core describes its own kinds. A host or system plugin with an object kind of its own registers
what the documents know about it: its section in the object list, the `data` keys a write may
change and its summary line:

```python
api.docs.register_kind(
    api.docs.KindDoc(
        kind="campaigns:clock",
        title="Clocks",
        data_keys={"segments": "4, 6 or 8", "filled": "how many are filled"},
    )
)
```

A kind the agent should create, not only change, also needs a creator
(`api.docs.register_creator`). Register everything before the urlconf copies `urlpatterns`.

## Uploads { #uploads }

Maps, images, audio and video come from a file, so writing the object list refuses them and shows
the `DocHost`'s `upload_hint`. The host serves the upload itself, usually as a signed upload URL
its MCP hands out. Its view checks the game master and the fields with `api.docs.gm_table` and
`api.docs.check_upload`, and the arriving file goes through `api.docs.upload`. [Uploads](../extending/reference/server-api.md#docs-uploads)
gives the order of the calls.

## Test them { #test }

Read each document as a game master, a player and an outsider, and write the object list once per
kind you registered. The core's own tests of `api.docs` lie in `server/taflor_server/tests/`
([Testing a host](testing-a-host.md)).
