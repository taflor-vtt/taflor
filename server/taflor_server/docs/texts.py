"""The texts the table documents share with a host's documents and prompts.

A host's campaign or plot document names its tables with ``tables_line``,
its instructions say what a table holds with ``TABLE_HOLDS``, and its prompt
on building a table starts with ``PROMPT_NOTES`` (the core's part: no token
sources, plot items or uploads, which are the host's).
"""

from taflor_server import protocol
from taflor_server.models import TableObject

DIE = TableObject.KIND_DIE
GMINFO = TableObject.KIND_GMINFO
DIE_SIDES_TEXT = ", ".join(map(str, protocol.DIE_SIDES))
# What dice are for, in the server instructions, the table lists, the
# campaign and plot documents, the table document and the object list.
DICE_PURPOSE = (
    "values the group tracks in play, such as counters, countdowns or the rounds left"
)
# What a table holds, for the server instructions, the table lists and the
# campaign and plot documents.
TABLE_HOLDS = (
    "maps, tokens, notes, GM info (text only the game master sees) and dice "
    f"({DICE_PURPOSE}) on a grid"
)
DIE_BASICS = (
    "A die lies on the table and shows a value until someone sets or rolls it; "
    f"it has {DIE_SIDES_TEXT} sides and is for {DICE_PURPOSE}."
)
DIE_SET_AND_ROLL = (
    'On its document, write "data": {"value": n} to set it and "roll": true to '
    "roll it: the server draws the value and open tables show the die tumble; "
    "it is no campaign roll and never explodes."
)
# Who may set and roll a die, in the words of the table document's
# ``player_permissions`` (``permissions.check_die_change``).
DICE_RULE = (
    "The game master sets and rolls every die. A player sets and rolls only "
    "unlocked dice they see: those they control (they placed it, or the game "
    'master gave it to them on the table) while the table\'s "player_permissions" '
    f'has "{DIE}": {{"value": true}}, and every one while "edit_all" is true, '
    f'whatever "{DIE}" says.'
)
DICE_HELP = (
    f'{DIE_BASICS} Place one by writing {{"kind": "{DIE}", '
    '"sides": 6, "value": 3, "position": ...} to the table\'s object list: '
    f"sides (default {protocol.DIE_DEFAULT_SIDES}), value a "
    "whole number from 1 to its sides (default its highest), skin one of the "
    f"dice skins the list names (default your own). {DIE_SET_AND_ROLL} "
    f"{DICE_RULE}"
)


def tables_line(tables_path):
    """One line for a campaign or plot document: where its tables are and what they hold."""
    return (
        f"Its virtual tables are listed at {tables_path}: {TABLE_HOLDS}. A "
        "table's object list (/tables/<id>/objects/index.md) says how to add "
        "each kind, a die too."
    )


PROMPT_NOTES = f"""\
Building a table:
- Read the table (/tables/<id>.md): its settings, its grid and what lies on \
it. Positions are cells of the table grid, counted from an object's top-left \
corner. The intro of /tables/<id>/objects/index.md documents every kind you \
can create there.
- Maps lie on the map layer. Such an image has no grid until you write one \
into its data on its object document; tokens need that grid to go "on" it.
- A battlemap with a grid can hide what the party hasn't explored yet: write \
"data": {{"fog": {{"enabled": true}}}} (with "range" and "style" if you like) \
on its object document. Player characters' tokens reveal it as they move; \
foes, NPCs and notes the game master controls in unexplored fog stay \
hidden from the players until a character comes near (pets and what players control \
stay in sight). "reset_fog": true explores a map afresh, and \
"remove_battlemap": true makes it a plain image again.
- Write what only the game master needs, such as secrets, background, scene \
notes and reminders, as GM info ("kind": "{GMINFO}": its name is the heading, \
its "text" Markdown, its "icon" a sigil), pinned where it applies, such as \
the room it describes on a battlemap. Give each chapter or map a heading: GM \
info with "section": true, which stays readable zoomed out. Players never \
see GM info, so don't write such text as hidden notes.
- Notes are for text the players will read, such as handouts, letters or \
what a scene shows them. Hide those the players should discover later \
("hidden": true) until the game master reveals them, like foes and secret \
NPCs; a sign they see at once stays visible. Old tables may still hold GM \
text as hidden notes: write "convert_to": "{GMINFO}" on such a note's \
document to turn it into GM info.
- Tokens go onto a map with "position": {{"on": "<map id>", "col": c, "row": r}}; \
"auto" and "near" take a spot that covers nothing, so they never land on a \
map. Keep foes and secret NPCs hidden until they appear.
- Use props and paths sparingly, where they help play. Place a die ("kind": \
"{DIE}", "sides", "value") where the group tracks a number during play; write \
"data": {{"value": n}} on its document to set it and "roll": true to roll it.
- Set the table's "start_view" on the first scene.
- Change or move an object through its own document \
(/tables/<id>/objects/<uuid>.md). Read the table again at the end and check \
every object's place and visibility."""
