"""The platform's side of the links: its records' changes reach the tables.

- Mirrored keys (a character's health, status effects and civic standing, a pet's health) go
  to every token of the record through ``api.sync_source``.
- A changed name, picture, owner, footprint or foe role/tier sends the tokens again
  (``api.object_changed``); a new player or GM tells the tables' clients
  (``api.members_changed``).
- A deleted record unlinks its tokens (``api.source_removed``); they keep their last data.
- A duplicated plot item stays one: its copy gets a link of its own (``api.objects_duplicated``).
"""

from django.db import transaction
from django.db.models.signals import m2m_changed, post_save, pre_delete, pre_save
from django.dispatch import receiver

from taflor_server import api
from taflor_server.testing.standin import host
from taflor_server.testing.standin.models import (
    Campaign,
    Character,
    Foe,
    Pet,
    Plot,
    ScopeLink,
    TokenLink,
    Vehicle,
)

#: The fields whose change sends the tokens again, per model.
SHOWN = {
    Character: ("name", "token_image", "player_id"),
    Pet: ("name", "token_image", "owner_id"),
    Vehicle: ("name", "token_image", "owner_id", "width", "length"),
    Foe: ("name", "token_image", "role", "tier"),
}


def mirrored(record):
    if isinstance(record, Character):
        values = {
            "health": host.health(record.health, record.max_health),
            "status_effects": list(record.status_effects),
            "civic": record.civic,
        }
        return values
    if isinstance(record, Pet):
        return {"health": host.health(record.health, record.max_health)}
    return {}


def tables_of_campaign(campaign):
    return api.tables(ScopeLink.objects.filter(campaign=campaign).values("game"))


@receiver(pre_save, sender=Character)
@receiver(pre_save, sender=Pet)
@receiver(pre_save, sender=Vehicle)
@receiver(pre_save, sender=Foe)
def remember_shown(sender, instance, **kwargs):
    fields = SHOWN[sender]
    old = (
        sender.objects.filter(pk=instance.pk).values(*fields).first()
        if instance.pk
        else None
    )
    instance._standin_changed = old is not None and any(
        old[field] != getattr(instance, field) for field in fields
    )
    instance._standin_player_changed = (
        old is not None
        and sender is Character
        and old["player_id"] != instance.player_id
    )


@receiver(post_save, sender=Character)
@receiver(post_save, sender=Pet)
@receiver(post_save, sender=Vehicle)
@receiver(post_save, sender=Foe)
def record_saved(sender, instance, created, **kwargs):
    if created:
        if sender is Character and instance.player_id and instance.campaign_id:
            for table in tables_of_campaign(instance.campaign):
                api.members_changed(table)
        return
    values = mirrored(instance)
    if values:
        api.sync_source(host.ref_of(instance), values)
    if getattr(instance, "_standin_changed", False):
        host.forget(instance)
    if getattr(instance, "_standin_player_changed", False) and instance.campaign_id:
        for table in tables_of_campaign(instance.campaign):
            api.members_changed(table)


@receiver(pre_delete, sender=Character)
@receiver(pre_delete, sender=Pet)
@receiver(pre_delete, sender=Vehicle)
@receiver(pre_delete, sender=Foe)
def record_deleted(sender, instance, **kwargs):
    api.source_removed(host.ref_of(instance))
    if sender is Character and instance.player_id and instance.campaign_id:
        campaign = instance.campaign
        transaction.on_commit(
            lambda: [
                api.members_changed(table) for table in tables_of_campaign(campaign)
            ]
        )


@receiver(post_save, sender=Campaign)
def campaign_saved(sender, instance, created, **kwargs):
    if not created:
        for table in tables_of_campaign(instance):
            api.members_changed(table)


@receiver(m2m_changed, sender=Plot.editors.through)
def editors_changed(sender, instance, action, **kwargs):
    if action in ("post_add", "post_remove", "post_clear") and isinstance(
        instance, Plot
    ):
        for link in ScopeLink.objects.filter(plot=instance):
            for table in link.game.tables.all():
                api.members_changed(table)


@receiver(api.objects_duplicated)
def copy_plot_item_links(sender, table, copies, **kwargs):
    """A copy of a kept handout or location is the same plot item."""
    links = {
        link.table_object_id: link
        for link in TokenLink.objects.filter(
            table_object__in=[original for original, _copy in copies]
        )
    }
    TokenLink.objects.bulk_create(
        TokenLink(table_object=copy, handout=link.handout, location=link.location)
        for original, copy in copies
        if (link := links.get(original.pk)) is not None
    )
