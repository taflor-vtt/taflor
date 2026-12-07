"""A game whose lock has an installed system plugin, ``pbta``, and a client plugin with
state documents, ``clocks``, their schemas in a folder of their own."""

import json
import shutil
import tempfile
from pathlib import Path
from unittest import mock

from django.test import TestCase

from taflor_server import locks
from taflor_server.documents import fanout, schemas, store
from taflor_server.host import ROLE_GM, ROLE_PLAYER, ROLE_VIEWER
from taflor_server.locks import Lock, Member
from taflor_server.testing.fixtures import make_game, make_user

GM, PLAYER, VIEWER = ROLE_GM, ROLE_PLAYER, ROLE_VIEWER

CHARACTER = {
    "type": "object",
    "required": ["stats", "harm"],
    "properties": {
        "stats": {
            "type": "object",
            "properties": {
                name: {"type": "integer", "minimum": -3, "maximum": 3}
                for name in ("cool", "hard", "hot", "sharp")
            },
            "additionalProperties": False,
        },
        "harm": {"type": "integer", "minimum": 0, "maximum": 6},
        "look": {"type": "string", "maxLength": 200, "x-taflor-limited": True},
        "notes": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
    },
}
MOVE = {"type": "object", "properties": {"text": {"type": "string"}}}
OPEN = {"type": "object"}

PBTA = {
    "id": "pbta",
    "version": "1.0.0",
    "kind": "system",
    "types": {
        "actor": {
            "character": {
                "schema": "schemas/character.json",
                "schemaVersion": 1,
                "playerCreatable": True,
            },
            "npc": {"schema": "schemas/open.json", "schemaVersion": 1},
        },
        "item": {"move": {"schema": "schemas/move.json", "schemaVersion": 1}},
        "plugin-state": {"notes": {"schema": "schemas/open.json", "schemaVersion": 1}},
    },
}
CLOCKS = {
    "id": "clocks",
    "version": "2.0.0",
    "kind": "client",
    "types": {
        "plugin-state": {"clock": {"schema": "schemas/open.json", "schemaVersion": 3}}
    },
}


def character(**changes):
    data = {"stats": {"cool": 1, "hard": 0, "hot": -1, "sharp": 2}, "harm": 0}
    data.update(changes)
    return data


def write_plugin(root, manifest, files):
    folder = Path(root) / manifest["id"] / manifest["version"]
    for path, value in files.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(value))
    return folder


def member(manifest, folder):
    return Member(
        id=manifest["id"],
        version=manifest["version"],
        kind=manifest["kind"],
        manifest=manifest,
        scope=locks.SCOPE_INSTANCE,
        tier="iframe",
        sha256=manifest["version"].replace(".", "") * 8,
        folder=folder,
        base=f"/plugins/{manifest['id']}/{manifest['version']}/",
    )


class DocumentsMixin:
    """A game with the system ``pbta`` and the plugin ``clocks`` on, its GM, two players
    and a viewer, and a second game with neither."""

    @classmethod
    def make_people(cls):
        cls.game = make_game(system="pbta")
        cls.other_game = make_game(system="pbta")
        cls.gm = make_user("doc-gm")
        cls.alice = make_user("alice")
        cls.bob = make_user("bob")
        cls.viewer = make_user("vera")

    def setUp(self):
        super().setUp()
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, True)
        files = {
            "schemas/character.json": CHARACTER,
            "schemas/move.json": MOVE,
            "schemas/open.json": OPEN,
        }
        self.manifests = {"pbta": PBTA, "clocks": CLOCKS}
        self.folders = {
            "pbta": write_plugin(self.root, PBTA, files),
            "clocks": write_plugin(self.root, CLOCKS, {"schemas/open.json": OPEN}),
        }
        self.locks = {
            self.game.pk: self.lock_with("pbta", "clocks"),
            self.other_game.pk: Lock(members=[], game_pk=self.other_game.pk),
        }
        schemas.forget()
        self.addCleanup(schemas.forget)
        # No held back broadcasts (and no timer threads) unless a test asks for them.
        self.enterContext(mock.patch.object(fanout.coalescer, "interval", 0))
        #: Locks a game's ``settings["test-lock"]`` names, as a stored lock would.
        self.named_locks = {}
        patcher = mock.patch.object(locks, "resolve", side_effect=self.resolve)
        patcher.start()
        self.addCleanup(patcher.stop)

    def resolve(self, game):
        named = (game.settings or {}).get("test-lock")
        if named is not None:
            return self.named_locks[named]
        return self.locks.get(game.pk, Lock(game_pk=game.pk))

    def lock_with(self, *plugin_ids):
        return Lock(
            members=[member(self.manifests[i], self.folders[i]) for i in plugin_ids],
            game_pk=self.game.pk,
        )

    def create(self, user=None, role=GM, **fields):
        fields.setdefault("system", "pbta")
        fields.setdefault("type", "actor")
        fields.setdefault("subtype", "character")
        fields.setdefault("name", "Rook")
        fields.setdefault("data", character())
        game = fields.pop("game", self.game)
        return store.create(game, user or self.gm, role, **fields)

    def set_access(self, user, role, document_id, **fields):
        """``access.set_access`` in ``self.game``, whose members are the four people."""
        from taflor_server.documents import access

        fields.setdefault(
            "members", [u.pk for u in (self.gm, self.alice, self.bob, self.viewer)]
        )
        return access.set_access(self.game, user, role, document_id, **fields)

    def assertRefused(self, code, function, *args, **kwargs):
        from taflor_server.protocol import ProtocolError

        with self.assertRaises(ProtocolError) as raised:
            function(*args, **kwargs)
        self.assertEqual(raised.exception.code, code, str(raised.exception))
        return raised.exception


class DocumentTestCase(DocumentsMixin, TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.make_people()
