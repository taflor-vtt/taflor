"""The document store over HTTP (SPEC §6.9): ``/api/v2/tables/<id>/docs/…``.

Access comes from the role on the table the URL names, as on its socket, and the table
must offer ``docs``. Writes go through the same functions as the socket's, so they reach
the sockets the same way (``fanout``). Refusals are ``{"error", "code"}`` with the status
of their code, plus ``path`` for ``doc.invalid`` and ``revision`` for ``doc.conflict``.
Session auth only, with Django's CSRF check on writes.
"""

import json
import uuid

from django.http import HttpResponse, JsonResponse
from django.utils.decorators import method_decorator
from django.utils.translation import gettext as _
from django.views import View
from django.views.decorators.csrf import csrf_protect

from taflor_server import archived, conf, locks, operations, protocol
from taflor_server.documents import access, errors, store
from taflor_server.documents.socket import PAGE
from taflor_server.host import ROLE_DENIED, ROLE_GM, get_host
from taflor_server.protocol import ProtocolError
from taflor_server.uploads import UploadError
from taflor_server.views import JsonRefusalsMixin, Refusal, get_table, read_json_object

#: The HTTP status of each refusal code (§6.9).
STATUS = {
    errors.DOC_INVALID: 400,
    errors.DOC_CONFLICT: 409,
    errors.DOC_FORBIDDEN: 403,
    protocol.OBJECT_UNKNOWN: 404,
    protocol.PAYLOAD_INVALID: 400,
    protocol.PAYLOAD_TOO_LARGE: 413,
    protocol.ROLE_VIEWER: 403,
    protocol.ROLE_DENIED: 403,
    protocol.CAPABILITY_MISSING: 404,
}
_FILTERS = ("system", "type", "subtype")


def refused(error):
    """The answer to a refused document operation, with its extra fields."""
    body = {"error": str(error), "code": error.code, **getattr(error, "fields", {})}
    return JsonResponse(body, status=STATUS.get(error.code, 400))


@method_decorator(csrf_protect, name="dispatch")
class DocsApiView(JsonRefusalsMixin, View):
    """The table, the user's role on it and the capability, for every document request.
    Writes need the session's CSRF token, whether the host has the middleware or not."""

    def dispatch(self, request, *args, **kwargs):
        try:
            return super().dispatch(request, *args, **kwargs)
        except ProtocolError as error:
            return refused(error)

    def setup_table(self, pk):
        table = get_table(pk)
        host = get_host()
        role = archived.role_at(table, self.request.user, host)
        if role == ROLE_DENIED:
            raise Refusal.for_role(role)
        if "docs" not in host.table_capabilities(table):
            raise Refusal(
                protocol.CAPABILITY_MISSING, _("This table keeps no documents."), 404
            )
        self.table, self.host, self.role = table, host, role
        self.game = table.game
        return table

    @property
    def user(self):
        return self.request.user

    def shaped(self, document, level=None):
        from taflor_server.documents.fanout import limited_keys

        if level is None:
            level = access.level(document, self.user, self.role)
        return access.shape(document, level, limited_keys(document, game=self.game))


class DocListView(DocsApiView):
    """GET: a page of the documents the user reads. POST: a new document."""

    http_method_names = ["get", "post"]

    def get(self, request, pk):
        self.setup_table(pk)
        filters = {}
        for name in _FILTERS:
            value = request.GET.get(name)
            if value:
                filters[name] = value[:64]
        parent = request.GET.get("parent") or store.DEFAULT
        cursor = request.GET.get("cursor") or None
        for value in (parent, cursor):
            if isinstance(value, str):
                try:
                    uuid.UUID(value)
                except ValueError:
                    raise Refusal(
                        protocol.PAYLOAD_INVALID, _("Invalid request."), 400
                    ) from None
        with locks.using_game(self.game):
            found = store.query(
                self.game,
                self.user,
                self.role,
                parent=parent,
                after=cursor,
                limit=PAGE,
                **filters,
            )
            docs = [self.shaped(document, level) for document, level in found]
        return JsonResponse(
            {
                "docs": docs,
                "cursor": str(found[-1][0].pk) if len(found) == PAGE else None,
            }
        )

    def post(self, request, pk):
        self.setup_table(pk)
        fields = read_json_object(request)
        required = ("system", "type", "name", "data")
        allowed = (*required, "subtype", "parent")
        if any(key not in fields for key in required) or set(fields) - set(allowed):
            raise Refusal(protocol.PAYLOAD_INVALID, _("Invalid request."), 400)
        with locks.using_game(self.game):
            document = store.create(
                self.game,
                self.user,
                self.role,
                system=fields["system"],
                type=fields["type"],
                subtype=fields.get("subtype"),
                name=fields["name"],
                data=fields["data"],
                parent=fields.get("parent"),
            )
            return JsonResponse(self.shaped(document), status=201)


class DocView(DocsApiView):
    """GET, PATCH (with ``If-Match``) and DELETE of one document."""

    http_method_names = ["get", "patch", "delete"]

    def get(self, request, pk, doc):
        self.setup_table(pk)
        with locks.using_game(self.game):
            document, level = store.get(self.game, self.user, self.role, doc)
            return JsonResponse(self.shaped(document, level))

    def patch(self, request, pk, doc):
        self.setup_table(pk)
        base = request.headers.get("If-Match", "").strip().strip('"')
        if not base.isdigit():
            raise Refusal(
                protocol.PAYLOAD_INVALID,
                _("A change needs If-Match with the document's revision."),
                400,
            )
        try:
            operations = json.loads(request.body)
        except (ValueError, RecursionError):
            raise Refusal(protocol.JSON_INVALID, _("Invalid JSON."), 400) from None
        with locks.using_game(self.game):
            document = store.update(
                self.game,
                self.user,
                self.role,
                doc,
                base=int(base),
                operations=operations,
            )
            return JsonResponse(self.shaped(document))

    def delete(self, request, pk, doc):
        self.setup_table(pk)
        store.delete(self.game, self.user, self.role, doc)
        return HttpResponse(status=204)


class DocAccessView(DocsApiView):
    """The GM's read (GET) and change (POST) of a document's access."""

    http_method_names = ["get", "post"]

    def members(self):
        return self.host.members(self.table)

    def get(self, request, pk, doc):
        self.setup_table(pk)
        if self.role != ROLE_GM:
            raise errors.forbidden(_("only the game master sets access"))
        document, _level = store.get(self.game, self.user, self.role, doc)
        if document.parent_id:
            raise errors.invalid(
                _("an embedded document has its parent's access: set it there")
            )
        rows = (
            document.access.filter(level__gte=access.LIMITED)
            .order_by("user_id")
            .values_list("user_id", "level")
        )
        return JsonResponse(
            {
                "id": str(document.pk),
                "owner": document.owner_id,
                "default_access": document.default_access,
                "users": [{"user_id": user, "level": level} for user, level in rows],
                "members": [
                    {"user_id": m.user_id, "name": m.name[:200], "role": m.role}
                    for m in self.members()
                ],
            }
        )

    def post(self, request, pk, doc):
        self.setup_table(pk)
        fields = read_json_object(request)
        if set(fields) - {"owner", "default_access", "users"} or not fields:
            raise Refusal(protocol.PAYLOAD_INVALID, _("Invalid request."), 400)
        change = access.set_access(
            self.game,
            self.user,
            self.role,
            doc,
            members=[member.user_id for member in self.members()],
            **fields,
        )
        with locks.using_game(self.game):
            return JsonResponse(self.shaped(change.document))


class DocImageView(DocsApiView):
    """POST a document's picture (``multipart/form-data``, field ``file``) or DELETE it."""

    http_method_names = ["post", "delete"]

    def post(self, request, pk, doc):
        self.setup_table(pk)
        upload = request.FILES.get("file")
        if upload is None:
            raise Refusal(protocol.PAYLOAD_INVALID, _("No file uploaded."), 400)
        if upload.size > operations.max_upload_bytes():
            raise Refusal(
                protocol.PAYLOAD_TOO_LARGE,
                _("The file is larger than %(size)s MB.")
                % {"size": conf.setting("TABLE_MAX_UPLOAD_MB")},
                413,
            )
        try:
            document = store.set_image(self.game, self.user, self.role, doc, upload)
        except UploadError as error:
            raise Refusal(protocol.PAYLOAD_INVALID, str(error), 400) from None
        with locks.using_game(self.game):
            return JsonResponse(self.shaped(document))

    def delete(self, request, pk, doc):
        self.setup_table(pk)
        document = store.set_image(self.game, self.user, self.role, doc, None)
        with locks.using_game(self.game):
            return JsonResponse(self.shaped(document))
