"""The library "Characters" (design-ex §4): the game's NPCs for the GM to
place, and "Keep as character" for a picture on the table.

``CharacterLibrary`` is a ``LibraryProvider`` (``taflor_server.host``):

- ``browse``: the game's NPCs, each an entry with ``count`` 1, so the GM can
  place one or ask for several ("Goblin 1" to "Goblin 4") in one drop.
  Player characters come from the token picker, not from here.
- ``add``: one token of the NPC. The core places as many as the GM asked for
  and numbers them.
- ``keep_kinds``, ``keep_as``: a picture on the table becomes a new NPC with
  a copy of that picture in its own ``image``, so deleting the table's
  picture doesn't break the character. The copy is saved inside
  ``api.remove_files_on_error``, because ``keep_as`` can run inside the
  core's transaction, and a rollback must take the file with it.
- ``kept``: which of the table's pictures were kept, from ``kept_from``, so
  the GM's table shows "Kept as" after a reload.

What ``keep_as`` and ``kept`` answer links the NPC's edit page, the page the
GM opens to fill in the rest.
"""

from django import forms
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.validators import FileExtensionValidator
from django.db import transaction
from django.db.models.functions import Lower
from django.urls import reverse
from django.utils.translation import gettext as _

from taflor_server import api
from taflor_server.standalone.characters import sync
from taflor_server.standalone.characters.models import KIND, PROVIDER_ID, Character

#: The most entries ``browse`` answers.
MAX_ENTRIES = 200
NAME_MAX_LENGTH = Character._meta.get_field("name").max_length
#: The picture types a character takes, the same as its form's.
PICTURE_TYPES = ("jpg", "jpeg", "png", "gif", "webp")


# --8<-- [start:describe]
def describe(character, game_key):
    """What ``keep_as`` and ``kept`` answer for a character: its name, and its
    edit page as the link the client offers (a kept character is an NPC,
    whose pages are the GM's)."""
    return {
        "name": character.name,
        "url": reverse(
            "characters:edit", kwargs={"game": game_key, "pk": character.pk}
        ),
    }


# --8<-- [end:describe]


# --8<-- [start:library]
class CharacterLibrary:
    id = PROVIDER_ID

    @property
    def label(self):
        return _("Characters")

    @property
    def keep_kinds(self):
        """Pictures only, and not battlemaps: a map is no character. An upload
        starts with "Don't keep", since most pictures aren't characters. Built
        per call, in the GM's language: the core takes a label only as a plain
        text."""
        return [
            {
                "kind": KIND,
                "label": _("Character"),
                "objects": [api.KIND_IMAGE],
                "preselect": False,
                "battlemaps": False,
            }
        ]

    def browse(self, table, user, query, path):
        npcs = Character.objects.filter(game_id=table.game_id, owner__isnull=True)
        if query:
            npcs = npcs.filter(name__icontains=query)
        return [
            {
                "id": str(npc.pk),
                "name": npc.name,
                "kind": KIND,
                "label": _("NPC"),
                "icon": "token",
                "image_url": npc.image_url,
                "count": 1,
            }
            for npc in npcs.order_by(Lower("name"), "pk")[:MAX_ENTRIES]
        ]

    def add(self, table, user, entry_id, at):
        pk = str(entry_id)
        if not pk.isdigit():
            raise LookupError(entry_id)
        npc = Character.objects.filter(
            game_id=table.game_id, owner__isnull=True, pk=int(pk)
        ).first()
        if npc is None:
            raise LookupError(entry_id)
        return [{"kind": api.KIND_TOKEN, "source": npc.ref.as_dict()}]

    # --8<-- [end:library]

    # --8<-- [start:keep_as]
    def keep_as(self, table, user, obj, kind, name):
        """A new NPC of the table's game from the picture ``obj``, named
        ``name`` (else the picture's name). None for another ``kind``,
        ``api.KeepRefused`` for anything but a picture with a file or a file
        that is no usable image, ``api.AlreadyKept`` for a picture kept
        before."""
        if kind != KIND:
            return None
        if obj.kind != api.KIND_IMAGE or not obj.file:
            raise api.KeepRefused(_("Only pictures can be kept as a character."))
        with api.remove_files_on_error(), transaction.atomic():
            # The table's lock, so a second keep (a double click) waits and
            # then finds the first one's character.
            api.table_lock(table)
            before = Character.objects.filter(
                game_id=table.game_id, kept_from=str(obj.pk)
            ).first()
            if before is not None:
                raise api.AlreadyKept(describe(before, table.game.key))
            file_name, content = _picture(obj)
            title = (name or obj.name or "").strip()[:NAME_MAX_LENGTH]
            character = Character(
                game_id=table.game_id,
                name=title or _("Character"),
                kept_from=str(obj.pk),
            )
            api.save_file(character.image, file_name, content, save=False)
            character.save()
            sync.forget_npcs(table.game_id)
        return describe(character, table.game.key)

    # --8<-- [end:keep_as]

    # --8<-- [start:kept]
    def kept(self, table, object_ids):
        ids = [str(object_id) for object_id in object_ids]
        characters = Character.objects.filter(game_id=table.game_id, kept_from__in=ids)
        key = table.game.key
        return {
            character.kept_from: describe(character, key) for character in characters
        }

    # --8<-- [end:kept]


def _picture(obj):
    """The table picture's file name and a checked copy of its bytes. It
    passed the core's upload checks once, and goes through the character
    picture's checks again, those of its form: the size cap, the file types
    and Pillow's verification."""
    file_name = obj.file.name.rsplit("/", 1)[-1]
    try:
        if obj.file.size > api.max_upload_bytes():
            raise api.KeepRefused(_("The picture is too large for a character."))
        with obj.file.open("rb") as handle:
            data = handle.read(api.max_upload_bytes() + 1)
    except OSError:
        raise api.KeepRefused(_("The picture could not be read.")) from None
    try:
        FileExtensionValidator(PICTURE_TYPES)(SimpleUploadedFile(file_name, b""))
        forms.ImageField().clean(SimpleUploadedFile(file_name, data))
    except ValidationError:
        raise api.KeepRefused(
            _("This file can't be used as a character's picture.")
        ) from None
    return file_name, ContentFile(data)


LIBRARY = CharacterLibrary()
