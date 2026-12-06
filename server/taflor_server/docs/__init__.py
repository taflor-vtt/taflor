"""Tables and their objects as Markdown documents (SPEC §9.3, seam S5).

A host serves these documents to its writers (an MCP server, an agent): it
mounts ``urlpatterns`` in its own document router, builds each document as
``DocClass(ctx, **route_kwargs)`` and calls ``read()``, ``write(fields)`` or
``delete()``. ``ctx`` needs ``ctx.user``. The documents raise only
``Http404``, ``PermissionDenied`` and ``ValidationError``.

What the host adds plugs in here:

- ``set_host(DocHost)``: its frontmatter, the owner line, absolute URLs, the
  upload hint;
- ``register_kind(KindDoc)``: what the documents know about a kind;
- ``register_creator(Creator)``: a kind the object list creates;
- ``register_document(route, DocClass, name)``: one more document of a table.

Hosts reach this module as ``api.docs``.
"""

from .core import (
    Doc,
    Entry,
    absolute_url,
    bullet,
    choices,
    document,
    flag,
    gm_table,
    index,
    object_path,
    objects_path,
    operation_errors,
    read_frontmatter,
    refuse_unknown,
    table_path,
)
from .creators import (
    COMMON_FIELDS,
    LAYERS,
    MAX_NAME,
    Creator,
    centred,
    create_object,
    creator,
    creator_help,
    creators,
    get_table_object,
    register_creator,
    table_props,
    unregister_creator,
)
from .files import (
    FILE_KINDS,
    AudioCreator,
    FileCreator,
    ImageCreator,
    MapCreator,
    MediaCreator,
    VideoCreator,
    check_upload,
    upload,
)
from .host import DefaultDocHost, DocHost, get_doc_host, set_host
from .kinds import Action, KindDoc, kind_doc, kind_docs, register_kind, unregister_kind
from .layout import Layout, object_title, token_source
from .placement import AUTO, POSITION_HINT, grid_under, parse_position, place, spot
from .tables import (
    TABLE_LIST_FIELDS,
    TABLE_LIST_INTRO,
    ObjectDoc,
    ObjectsIndex,
    TableDoc,
    create_table,
    register_document,
    table_entry,
    tables_index,
    unregister_document,
    urlpatterns,
)
from .texts import (
    DICE_HELP,
    DICE_PURPOSE,
    DICE_RULE,
    PROMPT_NOTES,
    TABLE_HOLDS,
    tables_line,
)

__all__ = [
    "AUTO",
    "COMMON_FIELDS",
    "DICE_HELP",
    "DICE_PURPOSE",
    "DICE_RULE",
    "FILE_KINDS",
    "LAYERS",
    "MAX_NAME",
    "POSITION_HINT",
    "PROMPT_NOTES",
    "TABLE_HOLDS",
    "TABLE_LIST_FIELDS",
    "TABLE_LIST_INTRO",
    "Action",
    "AudioCreator",
    "Creator",
    "DefaultDocHost",
    "Doc",
    "DocHost",
    "Entry",
    "FileCreator",
    "ImageCreator",
    "KindDoc",
    "Layout",
    "MapCreator",
    "MediaCreator",
    "ObjectDoc",
    "ObjectsIndex",
    "TableDoc",
    "VideoCreator",
    "absolute_url",
    "bullet",
    "centred",
    "check_upload",
    "choices",
    "create_object",
    "create_table",
    "creator",
    "creator_help",
    "creators",
    "document",
    "flag",
    "get_doc_host",
    "get_table_object",
    "gm_table",
    "grid_under",
    "index",
    "kind_doc",
    "kind_docs",
    "object_path",
    "object_title",
    "objects_path",
    "operation_errors",
    "parse_position",
    "place",
    "read_frontmatter",
    "refuse_unknown",
    "register_creator",
    "register_document",
    "register_kind",
    "set_host",
    "spot",
    "table_entry",
    "table_path",
    "table_props",
    "tables_index",
    "tables_line",
    "token_source",
    "unregister_creator",
    "unregister_document",
    "unregister_kind",
    "upload",
    "urlpatterns",
]
