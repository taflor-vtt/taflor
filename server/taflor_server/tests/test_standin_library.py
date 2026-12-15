"""The libraries through the core (§8.6, §6.9): browse, add, keep as, on the stand-in host.

Ported from PhaseSix's ``test_plot_items`` and ``test_world_items`` (cut point 5150f653):
the adventure's handouts, locations and scene foes and the world's wiki pages are the
stand-in's ``AdventureLibrary`` and ``WorldLibrary``; the core's endpoints check the role,
validate the entry against the provider's own listing, place and create the objects.
"""

import json
from unittest import mock

from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from PIL import Image
from taflor_protocol import validator

from taflor_server import operations, shaping
from taflor_server.host import DEFAULT_CAPABILITIES
from taflor_server.models import TableObject
from taflor_server.testing.sockets import TableSocketTestMixin, receive_until
from taflor_server.testing.standin import host as standin_host
from taflor_server.testing.standin.fixtures import (
    build_plot_table_world,
    image_file,
    standin,
)
from taflor_server.testing.standin.models import (
    Handout,
    Location,
    Plot,
    SceneFoe,
    TokenLink,
    WikiPage,
)
from taflor_server.tests.utils import has_message


class LibraryTestMixin:
    def setUp(self):
        super().setUp()
        build_plot_table_world(self)
        self.client.force_login(self.gm)

    def url(self, provider, action=None, table=None):
        kwargs = {"pk": (table or self.table).pk, "provider": provider}
        if action is None:
            return reverse("table:library", kwargs=kwargs)
        return reverse("table:library_action", kwargs={**kwargs, "action": action})

    def browse(self, provider, **params):
        response = self.client.get(self.url(provider), params)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["entries"]

    def post(self, provider, action, body, table=None):
        # The broadcasts go out once the request's transaction commits.
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(
                self.url(provider, action, table),
                json.dumps(body),
                content_type="application/json",
            )

    def add(self, provider, entry, **body):
        return self.post(provider, "add", {"entry": entry, "x": 0, "y": 0, **body})

    def added(self, provider, entry, **body):
        response = self.add(provider, entry, **body)
        self.assertEqual(response.status_code, 201, response.content)
        objects = [
            TableObject.objects.get(pk=shape["id"])
            for shape in response.json()["objects"]
        ]
        for obj, shape in zip(objects, response.json()["objects"], strict=True):
            self.assertEqual(shape, shaping.shape(obj, True))
        return objects


@standin
class AdventureLibraryTests(LibraryTestMixin, TableSocketTestMixin, TestCase):
    def test_the_table_page_lists_the_libraries_for_the_gm_only(self):
        detail = reverse("table:detail", kwargs={"pk": self.table.pk})
        library = self.client.get(detail).context["config"]["host"]["library"]
        self.assertEqual(
            library["providers"],
            [
                {
                    "id": "adventure",
                    "label": "Adventure",
                    "keep": [
                        {"kind": "handout", "label": "Handout", "objects": ["image"]},
                        {"kind": "location", "label": "Location", "objects": ["image"]},
                    ],
                    "kept": {},
                },
                {"id": "world", "label": "World", "keep": []},
            ],
        )
        self.assertEqual(
            library["url"],
            self.url("adventure").replace("/adventure/", "/{provider}/"),
        )
        self.client.force_login(self.player)
        self.assertNotIn("library", self.client.get(detail).context["config"]["host"])

    def test_malformed_keep_kinds_are_left_out_and_logged(self):
        detail = reverse("table:detail", kwargs={"pk": self.table.pk})
        declared = [
            "handout",
            {"label": "No kind"},
            {"kind": ""},
            {"kind": 3},
            {"kind": "map", "label": 7},
            {"kind": "scroll", "objects": "image"},
            {"kind": "scroll", "objects": ["image", None]},
            {"kind": "handout", "objects": ("image",)},
            {"kind": "anything"},
            {"kind": "careful", "preselect": False, "battlemaps": False},
            {"kind": "plain", "preselect": True, "battlemaps": True},
            {"kind": "odd", "preselect": "no"},
            {"kind": "odd", "battlemaps": 0},
        ]
        with (
            mock.patch.object(standin_host.AdventureLibrary, "keep_kinds", declared),
            self.assertLogs("taflor_server.views", "WARNING") as logs,
        ):
            response = self.client.get(detail)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["config"]["host"]["library"]["providers"][0]["keep"],
            [
                {"kind": "handout", "label": "handout", "objects": ["image"]},
                {"kind": "anything", "label": "anything"},
                # Since 0.12.0: only a false switch goes to the page; true is the default.
                {
                    "kind": "careful",
                    "label": "careful",
                    "preselect": False,
                    "battlemaps": False,
                },
                {"kind": "plain", "label": "plain"},
            ],
        )
        self.assertEqual(len(logs.records), 9)
        self.assertIn("'adventure'", logs.output[0])
        # Not a list at all: no keep kinds, the page still loads.
        with (
            mock.patch.object(standin_host.AdventureLibrary, "keep_kinds", 5),
            self.assertLogs("taflor_server.views", "WARNING"),
        ):
            response = self.client.get(detail)
        self.assertEqual(
            response.context["config"]["host"]["library"]["providers"][0]["keep"], []
        )

    def test_a_scenes_locations_and_handouts_come_in_the_order_they_were_linked(self):
        second = Handout.objects.create(plot=self.plot, name="Map", text="North")
        entries = self.browse("adventure")
        self.assertEqual(
            [(entry["kind"], entry["name"]) for entry in entries],
            [
                ("handout", "Letter"),
                ("handout", "Map"),
                ("location", "Docks"),
                ("foe", "Wolf"),
            ],
        )
        self.assertEqual(entries[1]["id"], f"handout:{second.pk}")
        self.assertIsNone(entries[1]["image_url"])
        self.assertEqual(
            [e["name"] for e in self.browse("adventure", q="LET")], ["Letter"]
        )

    def test_the_listing_carries_each_scenes_foes_with_their_count(self):
        (entry,) = [e for e in self.browse("adventure") if e["kind"] == "foe"]
        self.assertEqual(
            entry,
            {
                "id": f"foe:{self.scene_foe.pk}",
                "name": "Wolf",
                "kind": "foe",
                "label": "Scene foe",
                "icon": "foe",
                "count": 3,
                "image_url": None,
                "path": str(self.plot.pk),
            },
        )

    def test_an_entry_names_its_icon_and_label_beside_its_kind(self):
        self.assertEqual(
            {
                (entry["kind"], entry["label"], entry["icon"])
                for entry in self.browse("adventure")
            },
            {
                ("handout", "Handout", "handout"),
                ("location", "Location", "location"),
                ("foe", "Scene foe", "foe"),
            },
        )

    def test_the_labels_are_in_the_gms_language(self):
        self.client.defaults["HTTP_ACCEPT_LANGUAGE"] = "de"
        self.assertEqual(
            {entry["label"] for entry in self.browse("adventure")},
            {"Handout", "Ort", "Gegner der Szene"},
        )

    def test_a_bad_icon_or_label_is_left_out(self):
        entries = [
            {"id": "a", "name": "A", "kind": "Bild", "icon": "image", "label": "Bild"},
            {"id": "b", "name": "B", "kind": "x", "icon": "dragon", "label": 3},
            {"id": "c", "name": "C", "kind": "x", "icon": ["image"], "label": "  "},
            {"id": "d", "name": "D", "kind": "x", "label": "L" * 150},
            {"id": "e", "name": "E", "kind": "x", "label": "  Scene foe\n"},
        ]
        with mock.patch.object(
            standin_host.AdventureLibrary, "browse", return_value=entries
        ):
            listed = self.browse("adventure")
        self.assertEqual(
            listed[0],
            {"id": "a", "name": "A", "kind": "Bild", "icon": "image", "label": "Bild"},
        )
        self.assertEqual(listed[1], {"id": "b", "name": "B", "kind": "x"})
        self.assertEqual(listed[2], {"id": "c", "name": "C", "kind": "x"})
        self.assertEqual(listed[3]["label"], "L" * 100)
        self.assertEqual(listed[4]["label"], "Scene foe")
        # The provider's own dicts stay as they were.
        self.assertEqual(entries[1]["icon"], "dragon")

    def test_campaign_without_plot_lists_none(self):
        Plot.objects.all().delete()
        self.assertEqual(self.browse("adventure"), [])
        self.assertEqual(
            self.add("adventure", f"handout:{self.handout.pk}").status_code, 404
        )

    def test_the_listing_costs_the_same_queries_for_few_and_many_scenes(self):
        def queries():
            with CaptureQueriesContext(connection) as captured:
                self.browse("adventure")
            return len(captured)

        few = queries()
        for number in range(10):
            plot = Plot.objects.create(name=f"Scene {number}", campaign=self.campaign)
            Handout.objects.create(plot=plot, name=f"Note {number}", text="x")
            SceneFoe.objects.create(plot=plot, foe=self.foe, count=2)
        self.assertEqual(queries(), few)

    def test_everyone_gets_the_new_image(self):
        gm = self.join(self.gm)
        player = self.join(self.player)

        image, note = self.added("adventure", f"handout:{self.handout.pk}")

        self.assertEqual(
            (image.kind, image.name, image.hidden), ("image", "Letter", False)
        )
        self.assertEqual((image.width, image.height), (120, 80))
        with image.file.open("rb") as stored, Image.open(stored) as picture:
            self.assertEqual(picture.size, (120, 80))
        self.assertEqual(
            (note.kind, note.data["text"]), ("note", "Meet me at the docks.")
        )
        for socket in (gm, player):
            ids = [
                message["object"]["id"]
                for message in socket.receive_all()
                if message["type"] == "object.upserted"
            ]
            self.assertEqual(ids, [str(image.pk), str(note.pk)])

    def test_only_the_gm_gets_what_is_added_hidden(self):
        gm = self.join(self.gm)
        player = self.join(self.player)

        (image,) = self.added("adventure", f"location:{self.location.pk}", hidden=True)

        self.assertTrue(image.hidden)
        self.assertIn(
            str(image.pk),
            [m["object"]["id"] for m in gm.receive_all() if "object" in m],
        )
        self.assertEqual(player.receive_all(), [])

    def test_what_is_added_covers_nothing(self):
        first, _note = self.added("adventure", f"handout:{self.handout.pk}")
        second, _note = self.added("adventure", f"handout:{self.handout.pk}")
        boxes = [
            (obj.x, obj.y, obj.x + obj.width, obj.y + obj.height)
            for obj in TableObject.objects.filter(table=self.table)
        ]
        for index, a in enumerate(boxes):
            for b in boxes[index + 1 :]:
                self.assertFalse(
                    a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3], (a, b)
                )
        self.assertNotEqual((first.x, first.y), (second.x, second.y))

    def test_long_texts_get_taller_notes_up_to_a_limit(self):
        short = Handout.objects.create(plot=self.plot, name="Short", text="Hi")
        long = Handout.objects.create(plot=self.plot, name="Long", text="word " * 200)
        longest = Handout.objects.create(
            plot=self.plot, name="Longest", text="w " * 5000
        )
        heights = [
            self.added("adventure", f"handout:{item.pk}")[0].height
            for item in (short, long, longest)
        ]
        self.assertLess(heights[0], heights[1])
        self.assertEqual(heights[2], standin_host.NOTE_MAX_HEIGHT)

    def test_missing_or_foreign_things_are_not_found(self):
        other_world = build_other_campaign(self)
        foreign = Handout.objects.create(plot=other_world, name="Foreign", text="x")
        for entry in (
            f"handout:{foreign.pk}",
            "handout:999999",
            f"location:{self.handout.pk}",
            "scene:1",
            "nonsense",
        ):
            with self.subTest(entry=entry):
                response = self.add("adventure", entry)
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json()["code"], "object.unknown")
        self.assertEqual(self.post("nowhere", "add", {"entry": "x"}).status_code, 404)
        self.assertFalse(TableObject.objects.filter(table=self.table).exists())

    def test_a_folder_is_browsed_and_never_added(self):
        folder = {"id": "plot:1", "name": "Chapter one", "kind": "folder", "path": "1"}
        with (
            mock.patch.object(
                standin_host.AdventureLibrary, "browse", return_value=[folder]
            ),
            mock.patch.object(standin_host.AdventureLibrary, "add") as add,
        ):
            self.assertEqual(self.browse("adventure"), [folder])
            response = self.add("adventure", "plot:1")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "payload.invalid")
        add.assert_not_called()
        self.assertFalse(TableObject.objects.filter(table=self.table).exists())

    def test_unknown_what_or_invalid_position_is_refused(self):
        entry = f"handout:{self.handout.pk}"
        for body in (
            {"entry": entry, "x": "left", "y": 0},
            {"entry": entry, "x": float("inf"), "y": 0},
            {"entry": entry, "y": 0},
            {"entry": entry, "x": 0, "y": 0, "hidden": "yes"},
            {"entry": 5, "x": 0, "y": 0},
            {"x": 0, "y": 0},
        ):
            with self.subTest(body=body):
                response = self.client.post(
                    self.url("adventure", "add"),
                    json.dumps(body, allow_nan=True),
                    content_type="application/json",
                )
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "payload.invalid")
        response = self.client.post(
            self.url("adventure", "add"), "[1]", content_type="application/json"
        )
        self.assertEqual(response.json()["code"], "payload.invalid")
        response = self.client.post(
            self.url("adventure", "add"), "{", content_type="application/json"
        )
        self.assertEqual(response.json()["code"], "json.invalid")
        response = self.post("adventure", "remove", {})
        self.assertEqual(
            (response.status_code, response.json()["code"]), (405, "type.unknown")
        )
        self.assertFalse(TableObject.objects.filter(table=self.table).exists())

    def test_kinds_the_table_does_not_offer_are_refused(self):
        # A library may hand out any kind; the table's capabilities decide,
        # as for the GM's own objects (review-T7).
        entry = f"handout:{self.handout.pk}"
        for kind, capability in (
            ("dice:die", "dice"),
            ("paths:path", "paths"),
            ("gminfo:gminfo", "gminfo"),
        ):
            offered = DEFAULT_CAPABILITIES - {capability}
            with (
                self.subTest(kind=kind),
                mock.patch.object(
                    standin_host.AdventureLibrary,
                    "add",
                    return_value=[{"kind": "note"}, {"kind": kind}],
                ),
                mock.patch.object(
                    standin_host.StandInHost,
                    "table_capabilities",
                    return_value=offered,
                ),
            ):
                response = self.add("adventure", entry)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual(response.json()["code"], "capability.missing")
        # All or nothing: the note before it is gone too.
        self.assertFalse(TableObject.objects.filter(table=self.table).exists())

    def test_unusable_image_is_refused(self):
        self.handout.image.save("broken.png", image_file(), save=True)
        with self.handout.image.open("wb") as handle:
            handle.write(b"not a picture")
        response = self.add("adventure", f"handout:{self.handout.pk}")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "payload.invalid")
        # All or nothing: the handout's note is not added without its picture.
        self.assertFalse(TableObject.objects.filter(table=self.table).exists())

    def test_too_large_images_are_refused_as_too_large(self):
        # The code of the failing check (SPEC §6.9, §6.3).
        self.handout.image.save("map.png", image_file(), save=True)
        with override_settings(TABLE_MAX_UPLOAD_MB=0):
            response = self.add("adventure", f"handout:{self.handout.pk}")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "payload.too_large")
        with override_settings(TABLE_MAX_IMAGE_PIXELS=1):
            response = self.add("adventure", f"handout:{self.handout.pk}")
        self.assertEqual(response.json()["code"], "payload.too_large")
        self.assertFalse(TableObject.objects.filter(table=self.table).exists())

    def test_players_strangers_and_anonymous_are_refused(self):
        for user in (self.player, self.stranger, None):
            with self.subTest(user=user):
                if user is None:
                    self.client.logout()
                else:
                    self.client.force_login(user)
                self.assertEqual(
                    self.client.get(self.url("adventure")).status_code, 403
                )
                response = self.add("adventure", f"handout:{self.handout.pk}")
                self.assertEqual(response.status_code, 403)
                self.assertEqual(response.json()["code"], "role.denied")
                response = self.post(
                    "adventure",
                    "keep",
                    {"object": str(self.table.pk), "kind": "handout"},
                )
                self.assertEqual(response.status_code, 403)
        self.assertFalse(TableObject.objects.filter(table=self.table).exists())

    def test_viewers_are_refused_as_viewers(self):
        self.campaign.public = True
        self.campaign.save()
        self.client.force_login(self.stranger)
        response = self.add("adventure", f"handout:{self.handout.pk}")
        self.assertEqual(
            (response.status_code, response.json()["code"]), (403, "role.viewer")
        )
        self.assertFalse(TableObject.objects.filter(table=self.table).exists())


@standin
class SceneFoeTests(LibraryTestMixin, TableSocketTestMixin, TestCase):
    def test_gm_places_a_scene_foe_as_its_count_of_tokens(self):
        tokens = self.added("adventure", f"foe:{self.scene_foe.pk}", x=200, y=100)
        self.assertEqual(len(tokens), 3)
        ref = standin_host.ref_of(self.foe).as_dict()
        self.assertEqual(
            [(token.kind, token.name, token.source) for token in tokens],
            [("token", f"Wolf {number}", ref) for number in (1, 2, 3)],
        )
        for token in tokens:
            self.assertEqual(token.data["health"], {"value": 7, "max": 7})
            self.assertEqual(token.layer, TableObject.LAYER_TOKENS)
        # They stand next to each other, none on another.
        positions = {(token.x, token.y) for token in tokens}
        self.assertEqual(len(positions), 3)
        shape = shaping.shape(tokens[0], True)
        self.assertEqual(
            shape["meta"], {"standin": {"foe": {"role": "skirmisher", "tier": 2}}}
        )

    def foe_entry(self):
        return f"foe:{self.scene_foe.pk}"

    def names(self):
        return list(
            TableObject.objects.filter(table=self.table)
            .order_by("z", "name")
            .values_list("name", flat=True)
        )

    def test_the_gm_chooses_how_many_from_1_to_99(self):
        self.assertEqual(len(self.added("adventure", self.foe_entry(), count=1)), 1)
        self.assertEqual(len(self.added("adventure", self.foe_entry(), count=5)), 5)
        many = self.added("adventure", self.foe_entry(), count=99)
        self.assertEqual(len(many), 99)
        self.assertEqual(len({(token.x, token.y) for token in many}), 99)

    def test_99_cost_as_many_queries_as_1_beyond_the_hosts_meta(self):
        # The host's extend_object runs once per new object (its meta is then
        # cached); everything else is done once for all of them.
        def queries(count):
            with CaptureQueriesContext(connection) as captured:
                response = self.add("adventure", self.foe_entry(), count=count)
            self.assertEqual(len(response.json()["objects"]), count)
            return len(captured)

        with mock.patch.object(
            standin_host.StandInHost, "extend_object", return_value={}
        ):
            queries(1)  # the first request reads the session
            one, many = queries(1), queries(99)
        self.assertEqual(many, one)
        self.assertLessEqual(one, 40)
        with mock.patch.object(
            standin_host.StandInHost,
            "resolve",
            autospec=True,
            side_effect=standin_host.StandInHost.resolve,
        ) as resolve:
            shaping.forget_source([self.table.pk], standin_host.ref_of(self.foe))
            self.added("adventure", self.foe_entry(), count=20)
        # Once for the placing and once for the shapes' cache.
        self.assertEqual(resolve.call_count, 2)

    def test_counted_tokens_go_on_top_in_order_and_are_broadcast_each(self):
        TableObject.objects.create(
            table=self.table, kind="token", layer=TableObject.LAYER_TOKENS, z=5
        )
        gm = self.join(self.gm)
        player = self.join(self.player)
        tokens = self.added("adventure", self.foe_entry(), count=3)
        self.assertEqual([token.z for token in tokens], [6, 7, 8])
        self.assertEqual(
            [token.name for token in tokens], ["Wolf 1", "Wolf 2", "Wolf 3"]
        )
        for socket, for_gm in ((gm, True), (player, False)):
            shapes = [
                message["object"]
                for message in socket.receive_all()
                if message["type"] == "object.upserted"
            ]
            self.assertEqual(shapes, [shaping.shape(token, for_gm) for token in tokens])
        hidden = self.added("adventure", self.foe_entry(), count=2, hidden=True)
        self.assertTrue(all(token.hidden for token in hidden))
        self.assertEqual(len(gm.receive_all()), 2)
        self.assertEqual(player.receive_all(), [])

    def test_a_count_outside_1_to_99_or_not_a_number_is_refused(self):
        for count in (0, -1, 100, 2.5, "3", True, [3]):
            with self.subTest(count=count):
                body = {"entry": self.foe_entry(), "x": 0, "y": 0, "count": count}
                response = self.post("adventure", "add", body)
                self.assertEqual(response.status_code, 400, response.content)
                self.assertEqual(response.json()["code"], "payload.invalid")
        self.assertFalse(TableObject.objects.filter(table=self.table).exists())

    def test_only_an_entry_with_a_count_takes_one(self):
        response = self.add("adventure", f"handout:{self.handout.pk}", count=2)
        self.assertEqual(response.status_code, 400, response.content)
        self.assertEqual(response.json()["code"], "payload.invalid")
        self.assertFalse(TableObject.objects.filter(table=self.table).exists())

    def test_the_numbers_go_on_from_the_foes_tokens_on_the_table(self):
        self.added("adventure", self.foe_entry(), count=1)
        self.assertEqual(self.names(), ["Wolf"])
        self.added("adventure", self.foe_entry(), count=1)
        self.assertEqual(self.names(), ["Wolf", "Wolf 1"])
        self.added("adventure", self.foe_entry(), count=3)
        self.assertEqual(self.names(), ["Wolf", "Wolf 1", "Wolf 2", "Wolf 3", "Wolf 4"])
        # A token renamed by the GM, or another source's, doesn't count.
        TableObject.objects.filter(table=self.table, name="Wolf 4").update(name="Rex")
        self.added("adventure", self.foe_entry(), count=2)
        self.assertEqual(
            self.names(),
            ["Wolf", "Wolf 1", "Wolf 2", "Wolf 3", "Rex", "Wolf 4", "Wolf 5"],
        )

    def grid_map(self, size=50, x=0, y=0):
        return TableObject.objects.create(
            table=self.table,
            kind="image",
            layer="map",
            x=x,
            y=y,
            width=1000,
            height=1000,
            data={"grid": {"enabled": True, "size": size}},
        )

    def boxes(self, tokens):
        # A token's x/y is its top left.
        return sorted((token.x, token.y, token.width) for token in tokens)

    def test_the_tokens_snap_to_the_drop_cell_and_its_neighbours(self):
        self.grid_map()
        # Dropped inside the cell 200-250 x 100-150.
        tokens = self.added("adventure", self.foe_entry(), x=231, y=112, count=5)
        boxes = self.boxes(tokens)
        self.assertIn((200, 100, 50), boxes)
        for left, top, width in boxes:
            self.assertEqual(width, 50)
            self.assertEqual((left % 50, top % 50), (0, 0))
            # Each next to the drop cell or diagonal to it.
            self.assertLessEqual(max(abs(left - 200), abs(top - 100)), 50)
        self.assertEqual(len(set(boxes)), 5)

    def test_a_token_on_the_drop_cell_moves_the_first_to_a_neighbour(self):
        self.grid_map()
        TableObject.objects.create(
            table=self.table,
            kind="token",
            layer=TableObject.LAYER_TOKENS,
            x=200,
            y=100,
            width=50,
            height=50,
        )
        tokens = self.added("adventure", self.foe_entry(), x=231, y=112, count=1)
        [(left, top, width)] = self.boxes(tokens)
        self.assertNotEqual((left, top), (200, 100))
        self.assertEqual((left % 50, top % 50), (0, 0))
        self.assertLessEqual(max(abs(left - 200), abs(top - 100)), 50)

    def test_next_to_a_crowd_off_the_grid_the_tokens_stay_on_the_grid(self):
        # The S060 map: its grid lines lie at -480 + 64n and -358.4 + 64n.
        self.grid_map(size=64, x=-480, y=-358.4)
        # Tokens placed before the map, off its grid, around the drop point.
        for left in (-96, -32, 32):
            for top in (-96, -32, 32):
                TableObject.objects.create(
                    table=self.table,
                    kind="token",
                    layer=TableObject.LAYER_TOKENS,
                    x=left,
                    y=top,
                    width=64,
                    height=64,
                )
        tokens = self.added("adventure", self.foe_entry(), x=0, y=0, count=4)
        for left, top, width in self.boxes(tokens):
            self.assertEqual(width, 64)
            for off in ((left + 480) % 64, (top + 358.4) % 64):
                self.assertAlmostEqual(min(off, 64 - off), 0, places=6)
            # Clear of the crowd, but next to it.
            self.assertTrue(left >= 96 or left <= -160 or top >= 96 or top <= -160)
            self.assertLessEqual(max(abs(left), abs(top)), 4 * 64)

    def test_without_a_grid_the_tokens_stand_side_by_side_around_the_drop(self):
        tokens = self.added("adventure", self.foe_entry(), x=300, y=300, count=3)
        size = tokens[0].width
        self.assertIn((300 - size / 2, 300 - size / 2, size), self.boxes(tokens))
        for left, top, _width in self.boxes(tokens):
            # One token apart, no gap.
            self.assertEqual(
                ((left - 300 + size / 2) % size, (top - 300 + size / 2) % size), (0, 0)
            )

    def test_only_the_gm_places_foes_of_the_tables_plot(self):
        other_plot = build_other_campaign(self)
        foreign = SceneFoe.objects.create(plot=other_plot, foe=self.foe, count=1)
        self.assertEqual(self.add("adventure", f"foe:{foreign.pk}").status_code, 404)
        self.client.force_login(self.player)
        self.assertEqual(
            self.add("adventure", f"foe:{self.scene_foe.pk}").status_code, 403
        )
        self.assertFalse(TableObject.objects.filter(table=self.table).exists())

    def test_placing_many_costs_about_as_much_as_placing_few(self):
        def queries(count):
            self.scene_foe.count = count
            self.scene_foe.save()
            with CaptureQueriesContext(connection) as captured:
                self.added("adventure", f"foe:{self.scene_foe.pk}")
            return len(captured)

        few, many = queries(1), queries(8)
        # Each token costs its own create; the listing and the checks don't grow.
        self.assertLessEqual(many - few, 7 * (few - 1))


@standin
class KeepAsTests(LibraryTestMixin, TableSocketTestMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.image = self.added("adventure", f"location:{self.location.pk}")[0]
        self.location.delete()

    def keep(self, obj, kind="handout", name="Kept"):
        return self.post(
            "adventure", "keep", {"object": str(obj.pk), "kind": kind, "name": name}
        )

    def test_an_image_becomes_a_handout_or_location_of_the_tables_plot(self):
        response = self.keep(self.image, "handout", "Wanted poster")
        self.assertEqual(response.status_code, 200, response.content)
        handout = Handout.objects.get(name="Wanted poster")
        self.assertEqual(handout.plot, self.plot)
        with handout.image.open("rb") as stored, Image.open(stored) as picture:
            self.assertEqual(picture.size, (200, 100))
        described = {
            "kind": "handout",
            "id": handout.pk,
            "name": "Wanted poster",
            "plot_id": self.plot.pk,
        }
        self.assertEqual(response.json()["kept"], described)
        self.assertEqual(
            response.json()["object"]["meta"], {"standin": {"plot_item": described}}
        )
        # Players don't learn what it is in the adventure.
        self.assertNotIn(
            "meta", {k: v for k, v in shaping.shape(self.image, False).items() if v}
        )

        (location,) = self.added("adventure", f"handout:{handout.pk}")[:1]
        response = self.keep(location, "location", "")
        self.assertEqual(response.json()["kept"]["kind"], "location")
        self.assertEqual(Location.objects.get().name, location.name)

    def test_a_battlemap_is_kept_only_as_a_kind_that_keeps_battlemaps(self):
        self.image.layer = TableObject.LAYER_MAP
        self.image.save(update_fields=["layer"])
        kinds = [
            {"kind": "handout", "label": "Handout", "battlemaps": False},
            {"kind": "location", "label": "Location"},
        ]
        with mock.patch.object(standin_host.AdventureLibrary, "keep_kinds", kinds):
            response = self.keep(self.image, "handout")
            self.assertEqual(response.status_code, 400)
            self.assertEqual(response.json()["code"], "payload.invalid")
            self.assertFalse(Handout.objects.filter(name="Kept").exists())
            # Without the switch, as before 0.12.0: kept.
            self.assertEqual(self.keep(self.image, "location").status_code, 200)

    def test_an_image_on_the_table_is_kept_through_the_endpoint_and_broadcast(self):
        gm = self.join(self.gm)
        player = self.join(self.player)
        self.assertEqual(self.keep(self.image).status_code, 200)
        (message,) = [m for m in gm.receive_all() if m["type"] == "object.upserted"]
        self.assertEqual(
            message["object"]["meta"]["standin"]["plot_item"]["name"], "Kept"
        )
        (message,) = [m for m in player.receive_all() if m["type"] == "object.upserted"]
        self.assertEqual(message["object"]["meta"], {})

    def test_a_second_keep_is_refused_with_the_first_one(self):
        first = self.keep(self.image).json()["kept"]
        response = self.keep(self.image, "location", "Other")
        self.assertEqual(response.status_code, 409)
        answer = response.json()
        self.assertEqual(answer["code"], "keep.already")
        self.assertIn('"Kept"', answer["error"])
        handout = Handout.objects.get(name="Kept")
        self.assertEqual(answer["kept"], {**first, "url": handout.image.url})
        self.assertFalse(Location.objects.exists())

    def gm_page_libraries(self):
        detail = reverse("table:detail", kwargs={"pk": self.table.pk})
        config = self.client.get(detail).context["config"]
        validator("page-config/v1.json").validate(json.loads(json.dumps(config)))
        return config["host"].get("library", {}).get("providers")

    def test_the_gm_page_says_what_was_kept_after_a_reload(self):
        self.keep(self.image)
        handout = Handout.objects.get(name="Kept")
        second = self.added("adventure", f"handout:{handout.pk}")[0]
        self.keep(second, "location", "Harbour")
        location = Location.objects.get(name="Harbour")
        with mock.patch.object(
            standin_host.AdventureLibrary,
            "kept",
            autospec=True,
            side_effect=standin_host.AdventureLibrary.kept,
        ) as kept:
            adventure, world = self.gm_page_libraries()
        self.assertEqual(
            adventure["kept"],
            {
                str(self.image.pk): {"name": "Kept", "url": handout.image.url},
                str(second.pk): {"name": "Harbour", "url": location.image.url},
            },
        )
        # One call per page load, with every object of the table.
        self.assertEqual(kept.call_count, 1)
        _library, table, object_ids = kept.call_args.args
        self.assertEqual(table, self.table)
        self.assertEqual(
            sorted(object_ids),
            sorted(
                str(pk)
                for pk in self.table.tableobject_set.values_list("pk", flat=True)
            ),
        )
        # A library without the hook says nothing, as before 0.7.0.
        self.assertNotIn("kept", world)
        with mock.patch.object(standin_host.AdventureLibrary, "kept", None):
            self.assertNotIn("kept", self.gm_page_libraries()[0])
        # Players and viewers get no library at all, so nothing of it.
        with mock.patch.object(standin_host.AdventureLibrary, "kept") as kept:
            self.client.force_login(self.player)
            self.assertIsNone(self.gm_page_libraries())
        kept.assert_not_called()

    def test_a_malformed_kept_answer_is_left_out_and_logged(self):
        image = str(self.image.pk)
        answer = {
            image: {"name": "Map", "url": "/media/map.png", "plot_id": 3},
            "not-on-this-table": {"name": "Elsewhere"},
            self.added("adventure", f"handout:{self.handout.pk}")[0].pk: {"url": 5},
        }
        with (
            mock.patch.object(
                standin_host.AdventureLibrary, "kept", return_value=answer, create=True
            ),
            self.assertLogs("taflor_server.views", "WARNING") as logs,
        ):
            adventure = self.gm_page_libraries()[0]
        # Only the table's ids, and of each only its name and link.
        self.assertEqual(
            adventure["kept"], {image: {"name": "Map", "url": "/media/map.png"}}
        )
        self.assertEqual(len(logs.records), 1)
        with (
            mock.patch.object(
                standin_host.AdventureLibrary, "kept", return_value=[image]
            ),
            self.assertLogs("taflor_server.views", "WARNING"),
        ):
            self.assertEqual(self.gm_page_libraries()[0]["kept"], {})

    def test_a_kept_link_that_is_not_a_web_address_is_dropped(self):
        image = str(self.image.pk)
        for url in (
            "javascript:alert(1)",
            "data:text/html,x",
            " /media/map.png",
            "/a\nb",
        ):
            with (
                self.subTest(url=url),
                mock.patch.object(
                    standin_host.AdventureLibrary,
                    "kept",
                    return_value={image: {"name": "Map", "url": url}},
                ),
                self.assertLogs("taflor_server.views", "WARNING") as logs,
            ):
                # The name stays, the link goes.
                self.assertEqual(
                    self.gm_page_libraries()[0]["kept"], {image: {"name": "Map"}}
                )
            self.assertIn("kept url", logs.output[0])

    def test_a_kept_that_raises_costs_only_the_kept_line(self):
        with (
            mock.patch.object(
                standin_host.AdventureLibrary, "kept", side_effect=RuntimeError("bug")
            ),
            self.assertLogs("taflor_server.views", "ERROR") as logs,
        ):
            adventure, _world = self.gm_page_libraries()
        self.assertEqual(adventure["kept"], {})
        self.assertEqual(adventure["keep"][0]["kind"], "handout")
        self.assertIn("kept failed", logs.output[0])

    def test_a_duplicated_plot_item_stays_one(self):
        self.keep(self.image)
        gm = self.join(self.gm)
        with self.captureOnCommitCallbacks(execute=True):
            gm.send_json_to(
                {
                    "type": "object.duplicate",
                    "ids": [str(self.image.pk)],
                    "x": 0,
                    "y": 0,
                    "request": "r1",
                }
            )
            messages = receive_until(gm, has_message("object.upserted"))
        (message,) = [m for m in messages if m["type"] == "object.upserted"]
        handout = Handout.objects.get(name="Kept")
        self.assertEqual(
            TokenLink.objects.get(table_object_id=message["object"]["id"]).handout,
            handout,
        )
        self.assertEqual(TokenLink.objects.filter(handout=handout).count(), 2)

    def test_both_sides_are_deleted_on_their_own(self):
        self.keep(self.image)
        handout = Handout.objects.get(name="Kept")
        handout.delete()
        self.assertTrue(TableObject.objects.filter(pk=self.image.pk).exists())
        self.assertFalse(TokenLink.objects.exists())

        self.keep(self.image)
        self.image.delete()
        self.assertTrue(Handout.objects.filter(name="Kept").exists())
        self.assertFalse(TokenLink.objects.exists())

    def test_what_cannot_become_a_handout_is_refused_and_leaves_nothing(self):
        note = self.added("world", f"text:{self.market.pk}")[0]
        for obj, kind in ((note, "handout"), (self.image, "scene"), (self.image, "")):
            with self.subTest(kind=obj.kind, to=kind):
                response = self.keep(obj, kind)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["code"], "payload.invalid")
        response = self.post(
            "adventure", "keep", {"object": "nonsense", "kind": "handout"}
        )
        self.assertEqual(response.json()["code"], "payload.invalid")
        other = build_other_campaign(self)
        del other
        response = self.post(
            "world", "keep", {"object": str(self.image.pk), "kind": "handout"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertFalse(Handout.objects.filter(name="Kept").exists())
        self.assertFalse(TokenLink.objects.exists())

    def test_a_table_with_linked_images_loads_in_the_same_queries(self):
        def queries():
            shaping.forget_table(self.table)
            for obj in TableObject.objects.filter(table=self.table):
                shaping.forget_object(obj)
            with CaptureQueriesContext(connection) as captured:
                self.join(self.gm)
            return len(captured)

        self.keep(self.image)
        one = queries()
        for number in range(5):
            image = self.added("adventure", f"handout:{self.handout.pk}")[0]
            self.keep(image, name=f"Kept {number}")
        # The host is asked per object once (then cached); it stays linear and small.
        self.assertLessEqual(queries() - one, 5 * 2 * 3)


@standin
class WorldLibraryTests(LibraryTestMixin, TableSocketTestMixin, TestCase):
    def test_gm_lists_the_world_pages_that_offer_something(self):
        WikiPage.objects.create(world=self.world, title="Empty page")
        WikiPage.objects.create(
            world=self.world, title="Hidden", text="x", is_active=False
        )
        self.assertEqual(
            [(entry["kind"], entry["name"]) for entry in self.browse("world")],
            [("image", "Harbour city"), ("text", "Harbour city"), ("text", "Market")],
        )
        self.assertEqual(
            [e["name"] for e in self.browse("world", q="MARK")], ["Market"]
        )
        self.assertEqual(self.browse("world", q="nothing like it"), [])

    def test_results_are_capped(self):
        for number in range(standin_host.MAX_ENTRIES + 1):
            WikiPage.objects.create(
                world=self.world, title=f"Street {number:02}", text="x"
            )
        entries = self.browse("world", q="Street")
        self.assertEqual(len(entries), standin_host.MAX_ENTRIES)
        # An entry beyond the cap is added through the query that lists it.
        last = WikiPage.objects.get(title="Street 50")
        self.assertEqual(
            self.add("world", f"text:{last.pk}", q="Street").status_code, 404
        )
        self.assertEqual(
            self.add("world", f"text:{last.pk}", q="Street 50").status_code, 201
        )

    def test_campaign_without_world_lists_none(self):
        self.campaign.world = None
        self.campaign.save()
        self.assertEqual(self.browse("world"), [])
        self.assertEqual(self.add("world", f"text:{self.city.pk}").status_code, 404)

    def test_page_text_becomes_a_visible_note_without_wiki_markup(self):
        (note,) = self.added("world", f"text:{self.market.pk}")
        self.assertEqual((note.kind, note.name, note.hidden), ("note", "Market", False))
        self.assertEqual(note.data["text"], "Next to the harbour and the gate.")

    def test_hidden_adds_images_and_texts_hidden(self):
        (image,) = self.added("world", f"image:{self.city.pk}", x=100, y=50)
        self.assertEqual(
            (image.kind, image.name, image.hidden), ("image", "Harbour city", False)
        )
        self.assertEqual((image.width, image.height), (800, 400))
        self.assertTrue(image.file.name.startswith(f"table/{self.table.pk}/"))
        (hidden_image,) = self.added("world", f"image:{self.city.pk}", hidden=True)
        (hidden_note,) = self.added("world", f"text:{self.city.pk}", hidden=True)
        self.assertTrue(hidden_image.hidden and hidden_note.hidden)

    def test_missing_or_foreign_pages_are_not_found(self):
        other = build_other_campaign(self)
        foreign = WikiPage.objects.create(
            world=other.campaign.world, title="Far", text="x"
        )
        for entry in (f"text:{foreign.pk}", f"image:{self.market.pk}", "text:0", "x"):
            with self.subTest(entry=entry):
                self.assertEqual(self.add("world", entry).status_code, 404)


def build_other_campaign(test):
    """A plot of another campaign, in another world."""
    from taflor_server.testing.fixtures import make_user
    from taflor_server.testing.standin.models import Campaign, World

    world = World.objects.create(name="Other world")
    campaign = Campaign.objects.create(
        name="Other campaign", gm=make_user("other_gm"), world=world
    )
    return Plot.objects.create(name="Other plot", campaign=campaign)


class NumberedNamesTests(SimpleTestCase):
    def test_numbers_go_on_from_the_highest(self):
        names = operations.numbered_names
        self.assertEqual(names("Ghoul", 1, []), ["Ghoul"])
        self.assertEqual(names("Ghoul", 3, []), ["Ghoul 1", "Ghoul 2", "Ghoul 3"])
        self.assertEqual(names("Ghoul", 1, ["Ghoul"]), ["Ghoul 1"])
        self.assertEqual(
            names("Ghoul", 2, ["Ghoul 1", "Ghoul 3"]), ["Ghoul 4", "Ghoul 5"]
        )
        self.assertEqual(names("Ghoul", 1, ["Ghoul king 2", "Ghoulish"]), ["Ghoul"])

    def test_a_long_name_is_cut_for_its_number(self):
        length = TableObject._meta.get_field("name").max_length
        long = "x" * length
        self.assertEqual(operations.numbered_names(long, 1, []), [long])
        first, second = operations.numbered_names(long, 2, [])
        self.assertEqual((len(first), len(second)), (length, length))
        self.assertEqual((first[-2:], second[-2:]), (" 1", " 2"))
        # A cut name counts as the same name.
        self.assertEqual(
            operations.numbered_names(long, 1, [first, second])[0][-2:], " 3"
        )


class RenamedTokenNameTests(SimpleTestCase):
    def test_a_number_after_the_old_name_stays(self):
        name = operations.renamed_token_name
        self.assertEqual(name("Ghoul", "Ghast", "Ghoul"), "Ghast")
        self.assertEqual(name("Ghoul 3", "Ghast", "Ghoul"), "Ghast 3")
        self.assertEqual(name("Ghoul 0", "Ghast", "Ghoul"), "Ghast 0")
        # The source's name wins over one given by hand, and over another number.
        self.assertEqual(name("Scout", "Ghast", "Ghoul"), "Ghast")
        self.assertEqual(name("Ghoul king 2", "Ghast", "Ghoul"), "Ghast")
        self.assertEqual(name("Ghoul 3", "Ghast"), "Ghast")
        # A name that is the new one already, plain or numbered, stays.
        self.assertEqual(name("Ghast", "Ghast", "Ghoul"), "Ghast")
        self.assertEqual(name("Ghast 4", "Ghast", "Ghoul"), "Ghast 4")
        self.assertEqual(name("Ghast 4", "Ghast"), "Ghast 4")
        # A name that ends in a number is a name, not a numbered one.
        self.assertEqual(name("Agent 47", "Bond", "Agent 47"), "Bond")
        self.assertEqual(name("Agent 47 2", "Bond", "Agent 47"), "Bond 2")

    def test_a_long_name_is_cut_for_its_number(self):
        length = TableObject._meta.get_field("name").max_length
        old, new = "x" * length, "y" * (length + 5)
        (numbered,) = operations.numbered_names(old, 1, [old])
        self.assertEqual(operations.renamed_token_name(old, new, old), new[:length])
        renamed = operations.renamed_token_name(numbered, new, old)
        self.assertEqual((len(renamed), renamed[-2:]), (length, " 1"))
        self.assertEqual(operations.renamed_token_name(renamed, new, old), renamed)
