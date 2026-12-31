"""The data of the browser smoke (scripts/browser-smoke.sh), on a freshly migrated instance.

Runs in server/'s environment with the standalone settings. Setup is completed, and a game has a
game master, a player and a viewer, each an instance account with a password, one table for the
note and a second one with two markers, a prop and a note on the map layer. A second game has a
plugin with an overlay on images and maps (OVERLAY_JS) and a table with a battlemap whose left half
is explored. Prints what the smoke needs as JSON: the tables' paths, the three logins, the markers
and the prop (id and style), the map layer's note and the battlemap.
"""

import io
import json
import secrets
import sys
import zipfile

import django

django.setup()

from django.contrib.auth import get_user_model  # noqa: E402
from django.urls import reverse  # noqa: E402
from PIL import Image  # noqa: E402

from taflor_server import api  # noqa: E402
from taflor_server.fog import Mask  # noqa: E402
from taflor_server.installs import services  # noqa: E402
from taflor_server.models import TableObject, TableProp  # noqa: E402
from taflor_server.standalone.games.views import create_game  # noqa: E402
from taflor_server.standalone.models import (  # noqa: E402
    ROLE_GM,
    ROLE_PLAYER,
    ROLE_VIEWER,
    Membership,
)
from taflor_server.standalone.setup import state  # noqa: E402

state.complete()
game = create_game("Smoke")
logins = {}
users = {}
for name, role in (("gm", ROLE_GM), ("player", ROLE_PLAYER), ("viewer", ROLE_VIEWER)):
    password = secrets.token_urlsafe(16)
    user = get_user_model().objects.create_user(
        f"smoke-{name}", password=password, is_superuser=name == "gm"
    )
    Membership.objects.create(game=game, user=user, role=role)
    users[name] = user
    logins[name] = {"username": user.username, "password": password}
table = api.create_table(game, "Smoke table", users["gm"])
boxless_table = api.create_table(game, "Smoke markers and props", users["gm"])
TableProp.objects.create(
    identifier="smoke-lamp",
    names={"en": "Lamp"},
    procedural=TableProp.PROCEDURAL_LAMP,
)
boxless = [
    TableObject.objects.create(
        table=boxless_table,
        kind="markers:marker",
        x=-200,
        y=-100,
        width=64,
        height=64,
        data={"group": "position", "style": "markers:pin"},
    ),
    TableObject.objects.create(
        table=boxless_table,
        kind="markers:marker",
        x=100,
        y=0,
        width=120,
        height=120,
        data={"group": "effect", "style": "markers:fire"},
    ),
    # On the map layer a prop's box once got a battlemap's halo.
    TableObject.objects.create(
        table=boxless_table,
        kind="prop",
        layer="map",
        x=-200,
        y=150,
        width=160,
        height=160,
        data={"prop": "smoke-lamp"},
    ),
]
# A note on the map layer lies in the battlemap's halo.
map_note = TableObject.objects.create(
    table=boxless_table,
    kind="note",
    layer="map",
    x=100,
    y=200,
    width=160,
    height=100,
    data={"text": "Map note"},
)

# The overlay's plugin: a picture of stripes as an <img>, three bitmap px to a stripe and six to a
# world px, so at the camera's largest scale a stripe is three screen px wide. At any smaller
# raster they blur into grey. Two places can be clicked, one in the explored half and one in the
# fog. What the table calls lands in `smokeOverlay`. The smoke writes with its `ctx.table` and
# `ctx.objects` (`smokePlugin`), and what they tell each page lands in `smokePlugin.heard`.
OVERLAY_JS = """
const calls = (globalThis.smokeOverlay = []);
export default {
  activate(ctx) {
    const heard = [];
    globalThis.smokePlugin = { table: ctx.table, objects: ctx.objects, heard };
    ctx.table.on("change", () => heard.push({ event: "table", ext: ctx.table.ext() }));
    for (const event of ["added", "changed", "removed"]) {
      ctx.objects.on(event, ({ id, name, data }) => heard.push({ event, id, name, ext: data.ext ?? null }));
    }
    ctx.ui.imageOverlay({
      id: "places",
      kinds: ["map"],
      mount(el, overlay) {
        const canvas = document.createElement("canvas");
        canvas.width = canvas.height = 252;
        const paint = canvas.getContext("2d");
        for (let x = 0; x < 252; x += 3) {
          paint.fillStyle = x % 2 ? "#fff" : "#000";
          paint.fillRect(x, 0, 3, 252);
        }
        const tile = document.createElement("img");
        tile.src = canvas.toDataURL();
        tile.className = "smoke-tile";
        tile.style.cssText = "position: absolute; left: 309px; top: 249px; width: 42px; height: 42px;";
        el.append(tile);
        overlay.setPoints([
          { id: "port", x: 0.25, y: 0.75, label: "Port", boxes: [{ x: 0.2, y: 0.72, width: 0.1, height: 0.06 }] },
          { id: "fort", x: 0.75, y: 0.75, label: "Fort", radius: 20 },
        ]);
        return {
          update: (view) => void calls.push({ name: "update", scale: view.scale, visible: view.visible }),
          click: (point, { pointerType }) => void calls.push({ name: "click", id: point.id, pointerType }),
          hover: (point) => void calls.push({ name: "hover", id: point?.id ?? null }),
        };
      },
    });
  },
};
"""
OVERLAY_MANIFEST = {
    "manifestVersion": 2,
    "id": "smoke-overlay",
    "version": "1.0.0",
    "kind": "client",
    "title": {"en": "Smoke overlay"},
    "description": {"en": "The browser smoke's overlay."},
    "license": "MPL-2.0",
    "api": "^1.2",
    "permissions": [
        {"name": "objects.write", "reason": "The smoke's notes"},
    ],
    "entry": "main.js",
}
archive = io.BytesIO()
with zipfile.ZipFile(archive, "w") as files:
    files.writestr("table-plugin.json", json.dumps(OVERLAY_MANIFEST))
    files.writestr("main.js", OVERLAY_JS)
staged = services.install(
    {"type": "zip", "upload": archive.getvalue(), "filename": "smoke-overlay.zip"},
    actor=users["gm"],
)
services.commit(staged, actor=users["gm"], trust_code=True)
overlay_game = create_game("Smoke overlays")
for name, role in (("gm", ROLE_GM), ("player", ROLE_PLAYER)):
    Membership.objects.create(game=overlay_game, user=users[name], role=role)
services.enable(overlay_game, "smoke-overlay", actor=users["gm"])
overlay_table = api.create_table(overlay_game, "Smoke overlay", users["gm"])
# The welcome note would lie on the map.
TableObject.objects.filter(table=overlay_table).delete()
picture = io.BytesIO()
Image.new("RGB", (1200, 600), "#7a9a6a").save(picture, "PNG")
battlemap = api.create_file_object(
    overlay_table,
    users["gm"],
    picture.getvalue(),
    "image/png",
    0,
    0,
    name="Smoke map",
    kind="map",
    fields={
        "width": 1200,
        "height": 600,
        "locked": True,
        "data": {
            "grid": {"enabled": True, "size": 60},
            "fog": {"enabled": True, "range": 6},
        },
    },
)
mask = Mask.for_box(battlemap.width, battlemap.height)
for row in range(mask.rows):
    mask.bits |= ((1 << mask.cols // 2) - 1) << (row * mask.cols)
TableObject.objects.filter(pk=battlemap.pk).update(fog_explored=mask.encode())

json.dump(
    {
        "table": reverse("table:detail", args=[table.pk]),
        "login": reverse("login"),
        "logins": logins,
        "boxless_table": reverse("table:detail", args=[boxless_table.pk]),
        "boxless": [
            {"id": str(boxless_object.pk), "style": boxless_object.data.get("style")}
            for boxless_object in boxless
        ],
        "map_note": str(map_note.pk),
        "overlay_table": reverse("table:detail", args=[overlay_table.pk]),
        "overlay_map": str(battlemap.pk),
    },
    sys.stdout,
)
sys.stdout.write("\n")
