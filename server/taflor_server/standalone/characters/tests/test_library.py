"""The library "Characters" (design-ex §4): browse, add, keep as, through the
core's library endpoints on the characters host."""

import io
import json
from unittest import mock

from django.core.files.base import ContentFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from taflor_server import api
from taflor_server.models import TableObject
from taflor_server.standalone.characters import sync
from taflor_server.standalone.characters.library import LIBRARY
from taflor_server.standalone.characters.models import Character
from taflor_server.standalone.characters.tests.world import (
    CharactersWorld,
    on_characters_host,
)
from taflor_server.testing.fixtures import make_object
from taflor_server.tests.test_page_config import page_config


def png(size=(40, 20)):
    buffer = io.BytesIO()
    Image.new("RGB", size, "red").save(buffer, "PNG")
    return buffer.getvalue()


def character_files():
    """The stored character pictures, as names below the storage."""
    storage = Character._meta.get_field("image").storage
    if not storage.exists("characters"):
        return set()
    folders = storage.listdir("characters")[0]
    return {
        f"characters/{folder}/{name}"
        for folder in folders
        for name in storage.listdir(f"characters/{folder}")[1]
    }


def edit_url(game, character):
    """The character's edit page (``characters:edit``), spelled out."""
    return f"/g/{game.key}/characters/{character.pk}/edit/"


@on_characters_host
class LibraryTests(CharactersWorld, TestCase):
    def setUp(self):
        super().setUp()
        self.log_in(self.gm)
        self.picture = make_object(self.table, kind="image", name="Wanted poster")
        self.picture.file.save("poster.png", ContentFile(png()), save=True)

    def url(self, action=None):
        kwargs = {"pk": self.table.pk, "provider": "characters"}
        if action is None:
            return reverse("table:library", kwargs=kwargs)
        return reverse("table:library_action", kwargs={**kwargs, "action": action})

    def post(self, action, body):
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                self.url(action), json.dumps(body), content_type="application/json"
            )

    def keep(self, obj, name="Mira"):
        return self.post(
            "keep", {"object": str(obj.pk), "kind": "character", "name": name}
        )

    def described(self, character):
        return {"name": character.name, "url": edit_url(self.game, character)}

    # -- browse and add ----------------------------------------------------------

    def test_browse_lists_the_games_npcs(self):
        Character.objects.create(game=self.game, name="Archer")
        entries = self.client.get(self.url()).json()["entries"]
        self.assertEqual([entry["name"] for entry in entries], ["Archer", "Goblin"])
        goblin = entries[1]
        self.assertEqual(
            goblin,
            {
                "id": str(self.goblin.pk),
                "name": "Goblin",
                "kind": "character",
                "label": "NPC",
                "icon": "token",
                "image_url": None,
                "count": 1,
            },
        )
        found = self.client.get(self.url(), {"q": "gob"}).json()["entries"]
        self.assertEqual([entry["name"] for entry in found], ["Goblin"])

    def test_only_the_gm_browses(self):
        self.log_in(self.player)
        self.assertEqual(self.client.get(self.url()).status_code, 403)

    def test_add_places_numbered_tokens_of_an_npc(self):
        response = self.post(
            "add", {"entry": str(self.goblin.pk), "x": 0, "y": 0, "count": 3}
        )
        self.assertEqual(response.status_code, 201, response.content)
        tokens = TableObject.objects.filter(
            table=self.table, source__id=str(self.goblin.pk)
        )
        self.assertEqual(tokens.count(), 3)
        self.assertEqual(
            sorted(token.name for token in tokens), ["Goblin 1", "Goblin 2", "Goblin 3"]
        )

    def test_add_takes_only_this_games_npcs(self):
        for entry in (str(self.anna.pk), str(self.other_npc.pk), "x", "999999"):
            with self.subTest(entry=entry):
                with self.assertRaises(LookupError):
                    LIBRARY.add(self.table, self.gm, entry, None)
        self.assertEqual(
            LIBRARY.add(self.table, self.gm, str(self.goblin.pk), None),
            [{"kind": "token", "source": self.goblin.ref.as_dict()}],
        )

    # -- keep as ----------------------------------------------------------------

    def test_a_picture_becomes_an_npc_with_its_own_copy(self):
        response = self.keep(self.picture)
        self.assertEqual(response.status_code, 200, response.content)
        mira = Character.objects.get(name="Mira")
        self.assertIsNone(mira.owner)
        self.assertEqual(mira.game, self.game)
        self.assertEqual(mira.kept_from, str(self.picture.pk))
        self.assertEqual(response.json()["kept"], self.described(mira))
        self.assertNotEqual(mira.image.name, self.picture.file.name)
        self.assertTrue(mira.image.name.startswith("characters/"))
        with mira.image.open("rb") as stored:
            self.assertEqual(stored.read(), png())
        # The table's picture goes, the character keeps its own.
        self.picture.file.delete(save=False)
        self.picture.delete()
        self.assertTrue(mira.image.storage.exists(mira.image.name))

    def test_the_link_opens_the_kept_characters_page_for_the_gm(self):
        url = self.keep(self.picture).json()["kept"]["url"]
        mira = Character.objects.get(name="Mira")
        self.assertEqual(url, f"/g/{self.game.key}/characters/{mira.pk}/edit/")
        page = self.client.get(url)
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.context["character"], mira)
        # A kept character is an NPC: its page is the GM's alone.
        self.client.logout()
        self.log_in(self.player)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_the_npc_set_follows_a_kept_character(self):
        self.assertNotIn("Mira", {c.name for c in Character.objects.all()})
        before = sync.npc_ids(self.table.pk)
        self.keep(self.picture)
        mira = Character.objects.get(name="Mira")
        self.assertNotIn(str(mira.pk), before)
        self.assertIn(str(mira.pk), sync.npc_ids(self.table.pk))

    def test_the_name_falls_back_to_the_pictures(self):
        self.keep(self.picture, name="  ")
        self.assertTrue(Character.objects.filter(name="Wanted poster").exists())

    def test_a_second_keep_is_refused_with_the_first(self):
        self.keep(self.picture)
        response = self.keep(self.picture, name="Other")
        self.assertEqual(response.status_code, 409)
        answer = response.json()
        self.assertEqual(answer["code"], "keep.already")
        self.assertEqual(
            answer["kept"], self.described(Character.objects.get(name="Mira"))
        )
        self.assertFalse(Character.objects.filter(name="Other").exists())

    def test_the_gms_table_shows_it_kept_after_a_reload(self):
        self.keep(self.picture)
        mira = Character.objects.get(name="Mira")
        config = page_config(
            self.client.get(reverse("table:detail", kwargs={"pk": self.table.pk}))
        )
        library = config["host"]["library"]["providers"][0]
        self.assertEqual(library["id"], "characters")
        self.assertEqual(
            library["keep"],
            # Not a battlemap, and an upload starts with "Don't keep".
            [
                {
                    "kind": "character",
                    "label": "Character",
                    "objects": ["image"],
                    "preselect": False,
                    "battlemaps": False,
                }
            ],
        )
        self.assertEqual(library["kept"], {str(self.picture.pk): self.described(mira)})
        self.log_in(self.player)
        config = page_config(
            self.client.get(reverse("table:detail", kwargs={"pk": self.table.pk}))
        )
        self.assertNotIn("library", config["host"])

    def test_what_isnt_kept(self):
        token = make_object(self.table, kind="token", source=self.anna.ref)
        empty = make_object(self.table, kind="image", name="No file")
        text = make_object(self.table, kind="image", name="Text")
        text.file.save("notes.png", ContentFile(b"not a picture"), save=True)
        svg = make_object(self.table, kind="image", name="Vector")
        svg.file.save("vector.svg", ContentFile(png()), save=True)
        for obj in (token, empty, text, svg):
            with self.subTest(obj=obj.name):
                response = self.keep(obj)
                self.assertEqual(response.status_code, 400, response.content)
        with mock.patch.object(api, "max_upload_bytes", return_value=10):
            response = self.keep(self.picture)
        self.assertEqual(response.status_code, 400)
        self.assertIn("too large", response.json()["error"])
        self.assertEqual(Character.objects.filter(kept_from__gt="").count(), 0)
        self.assertIsNone(LIBRARY.keep_as(self.table, self.gm, self.picture, "map", ""))

    def test_a_failed_save_leaves_no_file(self):
        before = character_files()
        with (
            mock.patch.object(Character, "save", side_effect=RuntimeError("full")),
            self.assertRaises(RuntimeError),
        ):
            LIBRARY.keep_as(self.table, self.gm, self.picture, "character", "Mira")
        self.assertEqual(character_files(), before)
        self.assertFalse(Character.objects.filter(name="Mira").exists())

    def test_kept_answers_for_this_games_pictures_only(self):
        self.keep(self.picture)
        other = make_object(self.table, kind="image")
        mira = Character.objects.get(name="Mira")
        self.assertEqual(
            LIBRARY.kept(self.table, [self.picture.pk, other.pk]),
            {str(self.picture.pk): self.described(mira)},
        )
        self.assertEqual(LIBRARY.kept(self.other_table, [self.picture.pk]), {})
