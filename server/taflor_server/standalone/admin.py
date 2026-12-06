"""Plain Django admin for the standalone host's models, until the management
UI (SPEC §11). Invite tokens are never shown: only their digest is stored."""

from django.contrib import admin

from taflor_server.standalone.models import (
    GameAccount,
    InstanceSetting,
    Invite,
    Membership,
)


@admin.register(Membership)
class MembershipAdmin(admin.ModelAdmin):
    list_display = ("game", "user", "role", "created_at")
    list_filter = ("role",)
    search_fields = ("game__name", "game__key", "user__username")
    autocomplete_fields = ("game", "user")


@admin.register(Invite)
class InviteAdmin(admin.ModelAdmin):
    list_display = ("game", "role", "uses", "max_uses", "expires_at", "revoked_at")
    list_filter = ("role",)
    search_fields = ("game__name", "game__key")
    # New invites come from the game page, which shows the link once.
    readonly_fields = ("uses", "created_by", "created_at")
    fields = ("game", "role", "expires_at", "max_uses", "revoked_at", *readonly_fields)

    def has_add_permission(self, request):
        return False


@admin.register(GameAccount)
class GameAccountAdmin(admin.ModelAdmin):
    list_display = ("username", "game", "created_by", "created_at")
    search_fields = ("username", "game__name", "game__key")
    # The username is in the synthesized ``user.username`` too: no renaming here.
    readonly_fields = ("username", "user", "game", "created_by", "created_at")

    def has_add_permission(self, request):
        # A game account needs its user, which ``GameAccount.create_account`` makes.
        return False


@admin.register(InstanceSetting)
class InstanceSettingAdmin(admin.ModelAdmin):
    list_display = ("key", "value", "modified_at")
    search_fields = ("key",)
