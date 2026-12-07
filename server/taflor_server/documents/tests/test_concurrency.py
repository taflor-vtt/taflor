"""Two creates at the last free quota slot at once: one passes. The game's row lock
serialises them, so the second counts the first."""

import threading

from django.db import close_old_connections, connection
from django.test import TransactionTestCase, override_settings

from taflor_server.documents import schemas, store
from taflor_server.documents.tests.helpers import GM, DocumentsMixin
from taflor_server.models import Document
from taflor_server.protocol import PAYLOAD_TOO_LARGE, ProtocolError


@override_settings(TABLE_DOCUMENTS={"quota_documents": 2})
class LastQuotaSlotTest(DocumentsMixin, TransactionTestCase):
    def setUp(self):
        self.make_people()
        super().setUp()

    def test_one_of_two_concurrent_creates_passes(self):
        self.create()
        # Compile first, so both threads reach the game's lock together.
        schemas.entry(self.game, self.locks[self.game.pk], "pbta", "actor", "character")
        barrier = threading.Barrier(2)
        validate = schemas.validate
        results = []

        def slow_validate(*args, **kwargs):
            # Widen the window between the lock and the count.
            threading.Event().wait(0.2)
            return validate(*args, **kwargs)

        def create(name):
            try:
                barrier.wait()
                store.create(
                    self.game,
                    self.gm,
                    GM,
                    system="pbta",
                    type="actor",
                    subtype="character",
                    name=name,
                    data={"stats": {}, "harm": 0},
                )
                results.append("created")
            except ProtocolError as error:
                results.append(error.code)
            finally:
                close_old_connections()
                connection.close()

        schemas.validate = slow_validate
        try:
            threads = [
                threading.Thread(target=create, args=(name,)) for name in ("A", "B")
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(10)
        finally:
            schemas.validate = validate
        self.assertEqual(sorted(results), sorted(["created", PAYLOAD_TOO_LARGE]))
        self.assertEqual(Document.objects.filter(game=self.game).count(), 2)
