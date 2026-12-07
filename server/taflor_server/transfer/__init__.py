"""Game export and import (SPEC §11.4): a game as ``<game>.taflor.zip``.

- ``export``: ``export_game(game, out)`` writes the archive into a file: ``export.json``, one
  part per table, the documents in parts of at most ``DOCUMENTS_PER_PART``, and the files the
  records name under ``media/``. The schemas are the protocol's ``export/v1/``.

A host offers export and import only as ``TableHost.game_transfer()`` says, off in
``DefaultHost`` and on in the standalone hosts. The screens and the CLI ask it.
"""
