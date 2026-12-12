"""The welcome notes a new table of the standalone server starts with.

``StandaloneHost.table_created`` lays them out: one note for everyone at the table (moving
around, adding things, the note itself) and one for the game master (invites, hiding, GM info,
fog of war), hidden from the players. They are ordinary notes, created through the core (``api.create_objects``) with
the table's creator as their creator, so the game master edits or deletes them like any other.

Their language is the active one, which on a page is the browser's or else the instance's
(``language.InstanceLocaleMiddleware``). A game import or a copied table gets none: neither
calls ``table_created``.
"""

from django.urls import reverse
from django.utils.translation import gettext as _

from taflor_server import api

#: A welcome note's size and the gap between the two, in table pixels: side by side they fit a
#: phone's screen at the zoom a new table opens with there (50 %), and the longer text (the
#: German note for everyone) fits the height. A longer one would scroll in the note.
NOTE_WIDTH = 320
NOTE_HEIGHT = 640
NOTE_GAP = 32
#: Their look: an index card in handwriting, at the smaller text size.
LOOK = {"style": "papers:index", "font": "papers:hand", "size": "s"}


def everyone():
    """The note for everyone at the table: its name and its Markdown text."""
    return _("Welcome to the table"), "\n".join(
        [
            "## " + _("Welcome to the table"),
            "",
            _(
                "Everyone here sees the same things in the same places, and every change "
                "shows on all screens at once."
            ),
            "",
            "### " + _("Moving around"),
            "- "
            + _(
                "Drag with the middle mouse button, or hold the space bar and drag, to move "
                "your view."
            ),
            "- "
            + _("The mouse wheel zooms. The Home key shows everything on the table."),
            "- "
            + _(
                "On a touch screen, drag with one finger and pinch with two fingers to zoom."
            ),
            "",
            "### " + _("Adding things"),
            _(
                "*Add* in the bar at the bottom lists what you may put on the table: notes, "
                "images and maps, tokens, dice and whatever the game's plugins bring. You can "
                "also drop a picture from your computer onto the table."
            ),
            "",
            "### " + _("This note"),
            _(
                "The game master changes its text with a double-click, and removes it with a "
                "right click and *Delete*."
            ),
        ]
    )


def game_master(table):
    """The note for the game master: its name and its Markdown text."""
    invites = reverse("games:game", args=[table.game.key]) + "#invites"
    return _("For the game master"), "\n".join(
        [
            "## " + _("For the game master"),
            "",
            "### " + _("Inviting players"),
            _(
                "Players join through an invite link. Create one on the [game page](%(url)s) "
                "under *New invite* and send it to them."
            )
            % {"url": invites},
            "",
            "### " + _("Keeping secrets"),
            "- "
            + _(
                "Right-click an object and choose *Hide from players*: you still see it, "
                "the players don't. This note is hidden that way."
            ),
            "- "
            + _(
                "*Add* and *GM info* places a pin with text that only you see, for secrets "
                "and notes on the session."
            ),
            "- "
            + _(
                "*Fog of war* covers the parts of a battlemap the players haven't explored "
                "yet, and their tokens reveal it as they move. To switch it on, select the "
                "map and tick *Fog of war* in its panel *Battlemap*."
            ),
        ]
    )


def lay_out(table, user):
    """Put the welcome notes on ``table``, side by side, in the free spot nearest the middle
    (``api.place_free``), so they keep clear of whatever the table already holds."""
    # (name, text, hidden): the game master's note is hidden from the players.
    notes = [(*everyone(), False), (*game_master(table), True)]
    width = len(notes) * NOTE_WIDTH + (len(notes) - 1) * NOTE_GAP
    left, top = api.place_free(table, -width / 2, -NOTE_HEIGHT / 2, width, NOTE_HEIGHT)
    api.create_objects(
        table,
        [
            {
                "kind": api.KIND_NOTE,
                "name": name,
                "x": left + index * (NOTE_WIDTH + NOTE_GAP),
                "y": top,
                "width": NOTE_WIDTH,
                "height": NOTE_HEIGHT,
                "data": {"text": text, **LOOK},
                "hidden": hidden,
            }
            for index, (name, text, hidden) in enumerate(notes)
        ],
        user=user,
    )
