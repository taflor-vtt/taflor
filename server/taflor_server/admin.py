"""Plain Django admin for the table models, until the management UI (SPEC §11)."""

from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin import ModelAdmin, TabularInline
from django.templatetags.static import static
from django.urls import path
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

from taflor_server.forms import TablePropForm, prop_name_field
from taflor_server.models import (
    AuditEntry,
    Combat,
    Combatant,
    Document,
    DocumentAccess,
    DocumentMigration,
    Game,
    PluginRecord,
    RollRecord,
    Table,
    TableObject,
    TableObjectController,
    TableProp,
    UserPrefs,
)

# The table's three.js and its GLTFLoader (vendored with the table client).
PREVIEW_THREE = "table/js/vendor/three-0.169.0.module.min.js"
PREVIEW_LOADER = "table/js/vendor/three-0.169.0-GLTFLoader.js"


class TableObjectInline(TabularInline):
    model = TableObject
    fields = ("kind", "name", "layer", "hidden", "locked", "z")
    extra = 0
    show_change_link = True


class TableObjectControllerInline(TabularInline):
    """``controlled_by`` has its own through model, so it is edited here
    (``filter_horizontal`` can't take it)."""

    model = TableObjectController
    raw_id_fields = ("user",)
    extra = 0


@admin.register(Game)
class GameAdmin(ModelAdmin):
    search_fields = ("key", "name")
    list_display = ("name", "key", "system", "public_view", "modified_at")
    list_filter = ("public_view", "system")
    prepopulated_fields = {"key": ("name",)}


@admin.register(Table)
class TableAdmin(ModelAdmin):
    search_fields = ("name", "game__name", "game__key")
    list_display = ("name", "game", "modified_at")
    list_select_related = ("game",)
    raw_id_fields = ("game",)
    inlines = (TableObjectInline,)


@admin.register(TableObject)
class TableObjectAdmin(ModelAdmin):
    search_fields = ("name", "table__name")
    list_display = ("__str__", "table", "kind", "layer", "hidden", "locked")
    list_filter = ("kind", "layer", "hidden", "locked")
    list_select_related = ("table",)
    raw_id_fields = ("table", "created_by")
    inlines = (TableObjectControllerInline,)


@admin.register(UserPrefs)
class UserPrefsAdmin(ModelAdmin):
    search_fields = ("user__username", "game__key")
    list_display = ("user", "game", "modified_at")
    list_select_related = ("user", "game")
    raw_id_fields = ("user", "game")


class CombatantInline(TabularInline):
    model = Combatant
    fields = ("token", "initiative", "tiebreak", "joined_round")
    raw_id_fields = ("token",)
    extra = 0


@admin.register(Combat)
class CombatAdmin(ModelAdmin):
    list_display = ("table", "round", "started", "modified_at")
    list_select_related = ("table",)
    raw_id_fields = ("table", "active")
    inlines = (CombatantInline,)


@admin.register(TableProp)
class TablePropAdmin(ModelAdmin):
    """The table's 3D object library: editorial content.

    ``import/`` brings models in from Poly Pizza, Poly Haven, Sketchfab, .glb
    links or an upload; see ``prop_import``. Imported props start inactive
    and are switched on after a look at the live preview. The list links it
    (``admin/table/tableprop/change_list.html``).
    """

    list_display = (
        "preview_thumbnail",
        "name",
        "identifier",
        "model_kind",
        "credit_line",
        "size",
        "light_swatch",
        "ordering",
        "is_active",
    )
    list_display_links = ("preview_thumbnail", "name")
    list_editable = ("ordering", "is_active")
    list_filter = ("is_active", "source", "license", "procedural")
    search_fields = ("names", "identifier", "author", "source_url")
    readonly_fields = ("preview_large",)
    actions = ("activate", "deactivate")
    fieldsets = [
        # ``names`` stands for one name field per language (``get_fieldsets``).
        (None, {"fields": ("names", "identifier")}),
        (
            _("Model"),
            {
                "fields": (
                    "procedural",
                    "model_file",
                    "preview",
                    "preview_large",
                    "size",
                )
            },
        ),
        (
            _("Light"),
            {
                "fields": (
                    "light_color",
                    ("light_radius", "light_intensity", "light_flicker"),
                )
            },
        ),
        (
            _("Credits"),
            {
                "description": _(
                    "Shown to everyone at the table. Only CC0, CC-BY and CC-BY-SA "
                    "models may be used."
                ),
                "fields": (
                    ("source", "license"),
                    "source_url",
                    ("author", "author_url"),
                ),
            },
        ),
        (None, {"fields": (("ordering", "is_active"),)}),
    ]

    def get_form(self, request, obj=None, **kwargs):
        kwargs.setdefault("form", TablePropForm.for_languages())
        return super().get_form(request, obj, **kwargs)

    def get_fieldsets(self, request, obj=None):
        names = tuple(prop_name_field(code) for code, _label in settings.LANGUAGES)
        return [
            (
                title,
                {
                    **options,
                    "fields": tuple(
                        field
                        for item in options["fields"]
                        for field in (names if item == "names" else (item,))
                    ),
                },
            )
            for title, options in super().get_fieldsets(request, obj)
        ]

    @admin.display(description=_("model"))
    def model_kind(self, obj):
        return obj.get_procedural_display() if obj.procedural else obj.model_file.name

    @admin.display(description=_("credits"))
    def credit_line(self, obj):
        credit = obj.credit()
        if credit is None:
            return "–"
        parts = [credit["license"], credit["author"], credit["source"]]
        return " · ".join(part for part in parts if part)

    @admin.display(description=_("preview"))
    def preview_thumbnail(self, obj):
        return self._preview(obj, 48)

    @admin.display(description=_("preview"))
    def preview_large(self, obj):
        from taflor_server import importmap

        if not obj.model_file:
            return self._preview(obj, 240)
        return format_html(
            '<div class="table-prop-preview" data-model-url="{}" data-size="{}" '
            'data-three="{}" data-loader="{}" data-label-size="{}">'
            '<canvas class="table-prop-preview__canvas" width="360" height="280"></canvas>'
            '<div class="table-prop-preview__info"></div></div>'
            '<script type="importmap">{}</script>'
            '<link rel="stylesheet" href="{}">'
            '<script type="module" src="{}"></script>',
            obj.model_file.url,
            obj.size,
            static(PREVIEW_THREE),
            static(PREVIEW_LOADER),
            _("Size: {size} m (model: {model} m)"),
            mark_safe(importmap.import_map_json()),
            importmap.asset_url("table/admin/prop-admin.css"),
            importmap.asset_url("table/admin/prop-preview.js"),
        )

    @admin.display(description=_("light"))
    def light_swatch(self, obj):
        if not obj.light_color:
            return "–"
        return format_html(
            '<span style="display:inline-block;width:1.2em;height:1.2em;'
            "border-radius:50%;background:{};box-shadow:0 0 8px {};"
            'vertical-align:middle"></span> {} m {}',
            obj.light_color,
            obj.light_color,
            obj.light_radius,
            _("(flickers)") if obj.light_flicker else "",
        )

    def _preview(self, obj, size):
        if obj.preview:
            return format_html(
                '<img src="{}" alt="" style="width:{}px;height:{}px;'
                'object-fit:contain;border-radius:6px">',
                obj.preview.url,
                size,
                size,
            )
        if obj.model_file:
            return format_html(
                '<a href="{}" download>{}</a>', obj.model_file.url, _(".glb file")
            )
        return obj.get_procedural_display() if obj.procedural else "–"

    @admin.action(description=_("Activate"))
    def activate(self, request, queryset):
        count = queryset.update(is_active=True)
        self.message_user(
            request,
            _("%(count)d props activated.") % {"count": count},
            messages.SUCCESS,
        )

    @admin.action(description=_("Deactivate"))
    def deactivate(self, request, queryset):
        count = queryset.update(is_active=False)
        self.message_user(
            request,
            _("%(count)d props deactivated.") % {"count": count},
            messages.SUCCESS,
        )

    def get_urls(self):
        return [
            path(
                "import/",
                self.admin_site.admin_view(self.import_props),
                name="table_tableprop_import",
            ),
            *super().get_urls(),
        ]

    def import_props(self, request):
        from django.core.exceptions import PermissionDenied

        from taflor_server.prop_import import views as prop_import_views

        if not self.has_add_permission(request):
            raise PermissionDenied
        return prop_import_views.import_page(self, request)


class ReadOnlyAdmin(ModelAdmin):
    """Shows rows, changes none: the install services write them (SPEC §11.2), so the admin is
    never a path for installing or enabling plugins."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PluginRecord)
class PluginRecordAdmin(ReadOnlyAdmin):
    search_fields = ("plugin_id", "version", "sha256")
    list_display = (
        "plugin_id",
        "version",
        "tier",
        "kind",
        "game",
        "verified",
        "bundled",
        "installed_at",
    )
    list_filter = ("tier", "kind", "verified", "bundled")
    list_select_related = ("game",)


@admin.register(RollRecord)
class RollRecordAdmin(ReadOnlyAdmin):
    """The core's roll log, read only: the dice tray writes it."""

    search_fields = ("roll_id",)
    list_display = ("created_at", "game", "table", "user", "roll_id", "visibility")
    list_select_related = ("game", "table", "user")
    date_hierarchy = "created_at"


@admin.register(AuditEntry)
class AuditEntryAdmin(ReadOnlyAdmin):
    search_fields = ("action", "target", "actor_name", "sha256")
    list_display = ("at", "action", "target", "actor_name", "game")
    list_filter = ("action",)
    list_select_related = ("game",)
    date_hierarchy = "at"


class DocumentAccessInline(TabularInline):
    model = DocumentAccess
    raw_id_fields = ("user",)
    extra = 0

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Document)
class DocumentAdmin(ReadOnlyAdmin):
    """Documents change only through ``taflor_server.documents``, which validates them."""

    search_fields = ("name", "system", "type", "subtype", "game__key")
    list_display = (
        "name",
        "game",
        "system",
        "type",
        "subtype",
        "owner",
        "default_access",
        "revision",
        "modified_at",
    )
    list_filter = ("system", "type")
    list_select_related = ("game", "owner")
    inlines = [DocumentAccessInline]


@admin.register(DocumentMigration)
class DocumentMigrationAdmin(ReadOnlyAdmin):
    list_display = (
        "game",
        "system",
        "from_version",
        "to_version",
        "documents",
        "ran_at",
    )
    list_filter = ("system",)
    list_select_related = ("game",)
