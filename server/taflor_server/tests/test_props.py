"""3D props: the library, prop objects, sizing, carrying and the endpoint."""

import shutil
import tempfile
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import translation

from taflor_server import bundled, props
from taflor_server.models import TableObject, TableProp
from taflor_server.testing.fixtures import make_user
from taflor_server.testing.sockets import TableSocketTestMixin
from taflor_server.tests.utils import IN_MEMORY_LAYERS, create_table_world


def create_props(test):
    """Four props of the library, one of them retired."""
    test.candle = prop(
        "candle",
        "Candle",
        procedural="props-basic:candle",
        size=0.12,
        light_color="#ffb35c",
        light_flicker=True,
        ordering=2,
    )
    test.lamp = prop(
        "electric-lamp",
        "Electric lamp",
        procedural="props-basic:lamp",
        size=0.35,
        ordering=3,
    )
    test.chest = prop(
        "chest", "Chest", procedural="props-basic:candle", size=1.5, ordering=1
    )
    test.old = prop(
        "old-candle", "Old candle", procedural="props-basic:candle", is_active=False
    )


def prop(identifier, name, **fields):
    return TableProp.objects.create(identifier=identifier, names={"en": name}, **fields)


def prop_world(test):
    """The table world and the prop library."""
    create_table_world(test)
    create_props(test)


class TablePropModelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        prop_world(cls)

    def test_a_prop_is_a_model_file_or_a_procedural_mesh(self):
        for fields in (
            {},
            {"procedural": "props-basic:lamp", "model_file": "table_props/x.glb"},
        ):
            with self.subTest(fields=fields), self.assertRaises(ValidationError):
                TableProp(identifier="x", names={"en": "X"}, **fields).full_clean()
        TableProp(
            identifier="x", names={"en": "X"}, procedural="props-basic:lamp"
        ).full_clean()
        TableProp(
            identifier="y", names={"en": "Y"}, model_file="table_props/y.glb"
        ).full_clean()
        # Only .glb files and hex colours.
        bad = TableProp(
            identifier="x",
            names={"en": "X"},
            model_file="table_props/x.obj",
            light_color="orange",
        )
        with self.assertRaises(ValidationError) as caught:
            bad.full_clean()
        self.assertEqual(
            set(caught.exception.message_dict) - {"__all__"},
            {"model_file", "light_color"},
        )

        # The definition the table gets.
        self.assertEqual(
            self.candle.as_dict(),
            {
                "identifier": "candle",
                "name": "Candle",
                "model_url": None,
                "procedural": "props-basic:candle",
                "preview_url": None,
                "size": 0.12,
                "light": {
                    "color": "#ffb35c",
                    "radius": 3.0,
                    "intensity": 1.0,
                    "flicker": True,
                },
                "credit": None,
            },
        )
        self.assertIsNone(self.chest.as_dict()["light"])
        model = TableProp(
            identifier="m", names={"en": "M"}, model_file="table_props/m.glb"
        )
        self.assertTrue(model.as_dict()["model_url"].endswith("table_props/m.glb"))
        self.assertIsNone(model.as_dict()["procedural"])

    def test_a_procedural_mesh_is_one_a_bundled_plugin_builds(self):
        # D16: the bundled plugins decide; the choices name props-basic's two.
        self.assertEqual(
            bundled.ids("props"), ("props-basic:candle", "props-basic:lamp")
        )
        self.assertEqual(
            [value for value, _label in TableProp.PROCEDURAL_CHOICES],
            ["props-basic:candle", "props-basic:lamp"],
        )
        with tempfile.TemporaryDirectory() as root:
            # The bundled plugins without props-basic.
            for plugin in bundled.plugin_ids():
                if plugin != "props-basic":
                    shutil.copytree(bundled.PLUGINS_DIR / plugin, Path(root) / plugin)
            with bundled.using(bundled.discover(Path(root))):
                with self.assertRaises(ValidationError) as caught:
                    TableProp(
                        identifier="x", names={"en": "X"}, procedural="props-basic:lamp"
                    ).full_clean()
        self.assertEqual(
            caught.exception.message_dict["procedural"],
            ["No bundled plugin builds this procedural mesh."],
        )

    def test_the_database_refuses_both_or_neither(self):
        for fields in (
            {},
            {"procedural": "props-basic:lamp", "model_file": "table_props/x.glb"},
        ):
            with (
                self.subTest(fields=fields),
                self.assertRaises(IntegrityError),
                transaction.atomic(),
            ):
                TableProp.objects.create(identifier="x", names={"en": "X"}, **fields)

    def test_names_are_per_language(self):
        lantern = TableProp(
            identifier="lantern",
            names={"en": "Lantern", "de": "Laterne"},
            procedural="props-basic:lamp",
        )
        lantern.full_clean()
        for language, name in (
            ("en", "Lantern"),
            ("de", "Laterne"),
            ("de-at", "Laterne"),
            ("fr", "Lantern"),
        ):
            with self.subTest(language=language), translation.override(language):
                self.assertEqual(lantern.name, name)
                self.assertEqual(lantern.as_dict()["name"], name)
        # Without English any name serves, without names the identifier.
        with translation.override("fr"):
            self.assertEqual(
                TableProp(identifier="crate", names={"de": "Kiste"}).name, "Kiste"
            )
            self.assertEqual(TableProp(identifier="crate").name, "crate")
        for names in (["Lantern"], {"en": 1}, "Lantern"):
            with (
                self.subTest(names=names),
                self.assertRaises(ValidationError) as caught,
            ):
                TableProp(
                    identifier="x", names=names, procedural="props-basic:lamp"
                ).full_clean()
            self.assertIn("names", caught.exception.message_dict)

    def test_every_table_offers_the_active_props(self):
        self.assertEqual(
            list(TableProp.objects.active()), [self.chest, self.candle, self.lamp]
        )
        self.assertEqual(
            [p["identifier"] for p in props.library(self.table)],
            ["chest", "candle", "electric-lamp"],
        )


@override_settings(CHANNEL_LAYERS=IN_MEMORY_LAYERS)
class PropEndpointTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        prop_world(cls)
        cls.url = reverse("table:props", kwargs={"pk": cls.table.pk})

    def test_only_the_gm_gets_the_library(self):
        for user, status in (
            (None, 403),
            (self.stranger, 403),
            (self.player, 403),
            (self.gm, 200),
        ):
            with self.subTest(user=user):
                self.client.logout()
                if user:
                    self.client.force_login(user)
                self.assertEqual(self.client.get(self.url).status_code, status)

        # The library comes in order.
        library = self.client.get(self.url).json()["props"]
        self.assertEqual(
            [p["identifier"] for p in library], ["chest", "candle", "electric-lamp"]
        )
        self.assertEqual(self.client.post(self.url).status_code, 405)
        response = self.client.get(
            reverse("table:detail", kwargs={"pk": self.table.pk})
        )
        self.assertEqual(response.context["config"]["host"]["props"], {"url": self.url})


class PropAdminTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        prop_world(cls)
        cls.admin = make_user("admin", is_staff=True, is_superuser=True)

    def test_admin_pages_load(self):
        self.client.force_login(self.admin)
        # A preview image shows in the list and on the change page.
        self.candle.preview = SimpleUploadedFile(
            "candle.png", b"x", content_type="image/png"
        )
        self.candle.save()
        for url in (
            reverse("admin:table_tableprop_changelist"),
            reverse("admin:table_tableprop_add"),
            reverse("admin:table_tableprop_change", args=[self.candle.pk]),
        ):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)


class PropSocketTests(TableSocketTestMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        prop_world(cls)

    def add_map(self, grid=None, x=0, y=0, size=1000):
        return TableObject.objects.create(
            table=self.table,
            kind="map",
            name="Map",
            layer="map",
            x=x,
            y=y,
            width=size,
            height=size,
            z=0,
            data={"grid": grid} if grid else {},
        )

    def join(self, user):
        socket = self.sockets.open(self.table, user)
        connected, _code = socket.connect()
        self.assertTrue(connected)
        state = socket.receive_json_from()
        self.assertEqual(state["type"], "state")
        return socket, state

    def create(self, socket, **fields):
        socket.send_json_to({"type": "object.create", "kind": "prop", **fields})
        return socket.receive_json_from()

    def test_gm_places_a_prop_sized_from_the_grid(self):
        self.add_map({"enabled": True, "size": 50, "amount": 1.5, "unit": "m"})
        gm, _state = self.join(self.gm)

        message = self.create(gm, x=500, y=400, data={"prop": "chest"})

        prop = message["object"]
        self.assertEqual(message["type"], "object.upserted")
        # 1.5 m on a grid of 1.5 m per 50 px cell.
        self.assertEqual((prop["width"], prop["height"]), (50, 50))
        self.assertEqual((prop["x"], prop["y"]), (475, 375))
        self.assertEqual(
            (prop["kind"], prop["layer"], prop["name"]), ("prop", "objects", "Chest")
        )
        self.assertEqual(prop["data"], {"prop": "chest"})

    def test_sizes_in_feet_tiny_props_and_off_the_maps(self):
        self.add_map({"enabled": True, "size": 60, "amount": 5, "unit": "ft"})
        gm, _state = self.join(self.gm)
        # 1.5 m = 4.92 ft = 0.98 cells of 5 ft.
        chest = self.create(gm, x=100, y=100, data={"prop": "chest"})["object"]
        self.assertAlmostEqual(chest["width"], 59.06, places=2)
        # A 12 cm candle would be 1.4 px: it gets the minimum.
        candle = self.create(gm, x=100, y=100, data={"prop": "candle"})["object"]
        self.assertEqual(candle["width"], 24)
        # Off every map.
        off = self.create(gm, x=5000, y=5000, data={"prop": "chest"})["object"]
        self.assertEqual((off["width"], off["height"]), (64, 64))

    def test_sizes_in_every_unit(self):
        """A chest (1.5 m) on a cell of 0.01 of each unit, and on a world map's cell."""
        prop = TableProp.objects.get(identifier="chest")
        for unit, width in (
            ("m", 7500.0),
            ("ft", 24606.3),
            ("km", 24),
            ("mi", 24),
        ):
            with self.subTest(unit=unit):
                battlemap = self.add_map(
                    {"enabled": True, "size": 50, "amount": 0.01, "unit": unit}
                )
                self.assertEqual(props.box_size(self.table, prop, 100, 100), width)
                battlemap.data["grid"]["amount"] = 1000
                battlemap.save()
                self.assertEqual(props.box_size(self.table, prop, 100, 100), 24)
                battlemap.delete()
        # Big enough on a fine grid, the size comes from the unit: 1.5 m of 10 m.
        self.add_map({"enabled": True, "size": 800, "amount": 0.01, "unit": "km"})
        self.assertEqual(props.box_size(self.table, prop, 100, 100), 120)

    def test_players_unknown_and_inactive_props_are_refused(self):
        TableObject.objects.create(
            table=self.table, kind="prop", name="Old", data={"prop": "old-candle"}
        )
        gm, gm_state = self.join(self.gm)
        player, player_state = self.join(self.player)
        for state in (gm_state, player_state):
            with self.subTest(gm=state is gm_state):
                # The active props, and the inactive one that lies on the table.
                self.assertEqual(
                    set(state["props"]),
                    {"chest", "candle", "electric-lamp", "old-candle"},
                )
                self.assertEqual(state["props"]["candle"], self.candle.as_dict())

        message = self.create(player, x=0, y=0, data={"prop": "candle"})
        self.assertEqual(
            message,
            {
                "type": "error",
                "code": "role.denied",
                "message": "only the game master may do this",
            },
        )
        for data in (
            {"prop": "dragon"},
            {"prop": "old-candle"},
            {},
            {"prop": "candle", "glow": 1},
        ):
            with self.subTest(data=data):
                message = self.create(gm, x=0, y=0, data=data)
                self.assertEqual(message["type"], "error")
        count = TableObject.objects.filter(kind="prop").count
        self.assertEqual(count(), 1)

    def test_gm_switches_the_light_and_bad_data_is_refused(self):
        gm, _state = self.join(self.gm)
        prop = self.create(gm, x=0, y=0, data={"prop": "candle"})["object"]

        def update(data):
            gm.send_json_to(
                {"type": "object.update", "id": prop["id"], "patch": {"data": data}}
            )
            return gm.receive_json_from()

        message = update({"light": False})
        self.assertEqual(message["object"]["data"], {"prop": "candle", "light": False})
        for data in ({"light": "off"}, {"prop": "old-candle"}, {"colour": "red"}):
            with self.subTest(data=data):
                self.assertEqual(update(data)["type"], "error")
        self.assertEqual(update({"prop": "chest"})["object"]["data"]["prop"], "chest")

    def test_props_ride_on_a_moved_and_resized_battlemap(self):
        battlemap = self.add_map(
            {"enabled": True, "size": 50, "amount": 1, "unit": "m"}
        )
        gm, _state = self.join(self.gm)
        prop = self.create(gm, x=275, y=275, data={"prop": "chest"})["object"]
        self.assertEqual((prop["x"], prop["width"]), (237.5, 75))

        gm.send_json_to(
            {
                "type": "object.update",
                "id": str(battlemap.pk),
                "patch": {
                    "x": 100,
                    "width": 2000,
                    "height": 2000,
                    "data": {
                        "grid": {"enabled": True, "size": 100, "amount": 1, "unit": "m"}
                    },
                },
            }
        )
        gm.receive_json_from()
        carried = gm.receive_json_from()["object"]

        # Twice the map and the grid: twice the size, still 1.5 m; centre at
        # 2 × 275 + 100.
        self.assertEqual(carried["id"], prop["id"])
        self.assertEqual(carried["width"], 150)
        self.assertEqual(carried["x"] + carried["width"] / 2, 650)
