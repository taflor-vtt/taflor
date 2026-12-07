"""Plain Django admin for the characters, until their pages (EX-3). Every
change tells the tables, as the pages will (``sync``)."""

from django.contrib import admin

from taflor_server.standalone.characters import sync
from taflor_server.standalone.characters.models import Character


@admin.register(Character)
class CharacterAdmin(admin.ModelAdmin):
    list_display = ("name", "game", "owner", "health", "health_max", "condition")
    search_fields = ("name", "game__name", "game__key")
    autocomplete_fields = ("owner",)

    def save_model(self, request, obj, form, change):
        obj.clamp()
        super().save_model(request, obj, form, change)
        if change:
            sync.values_changed(obj)
        sync.shown_changed(obj)

    def delete_model(self, request, obj):
        ref = obj.ref
        super().delete_model(request, obj)
        sync.removed(ref, obj.game_id)

    def delete_queryset(self, request, queryset):
        gone = [(character.ref, character.game_id) for character in queryset]
        super().delete_queryset(request, queryset)
        for ref, game_id in gone:
            sync.removed(ref, game_id)
