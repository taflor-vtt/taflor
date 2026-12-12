"""The character pages.

- ``character_list``: the game's characters as cards. The GM sees the
  player characters and the NPCs, a player their own characters and the
  rest of the party, never the NPCs.
- ``new``, ``edit``, ``delete``: a player for their own characters, the GM
  for all, and only the GM chooses who plays one.
- ``sheet``: the mini sheet, also in the table's panel (``host.sheets``):
  health, condition and the rolls (initiative, 1d20 with the bonus, any
  roll typed in), each a form that posts to its action and comes back. The
  sheet shows the last roll it made.

The roles are the standalone's game membership. Viewers, strangers and a
player who asks for an NPC get 404, as on the other game pages, so nobody
learns which characters exist.
"""

import random

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models.functions import Lower
from django.http import Http404, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.utils.text import Truncator
from django.utils.translation import gettext as _
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from taflor_server import api
from taflor_server.host import ROLE_GM, ROLE_PLAYER, get_host
from taflor_server.standalone.characters import rules, sync
from taflor_server.standalone.characters.dice import DICE
from taflor_server.standalone.characters.forms import CharacterForm, ConditionForm
from taflor_server.standalone.characters.models import Character
from taflor_server.standalone.characters.provider import initiative_spec
from taflor_server.standalone.games.views import game_login_required, membership_or_404
from taflor_server.standalone.host import member_name

ROLL_INITIATIVE = "initiative"
ROLL_D20 = "d20"
#: A roll typed into the sheet's roll field, offered with the d20.
ROLL_TYPED = "typed"
# A typed roll is at most as long as the sheet's field takes (maxlength), and its error shows
# the first characters of what didn't parse.
ROLL_MAX_LENGTH = 200
ROLL_ECHO_LENGTH = 40
#: The session key of the sheet's last roll: ``{"pk", "label", "total", "dice", "more",
#: "mark"}``, each die ``{"value", "dropped"}``.
LAST_ROLL = "taflor-characters-last-roll"
#: The dice of a roll the sheet shows one by one, the rest as "…".
MAX_DICE_SHOWN = 12
#: The steps of the sheet's health buttons.
HEALTH_STEPS = {"-1": -1, "+1": 1}


def participant_or_404(user, key):
    """``user``'s membership as a GM or player of the game ``key``: 404 for
    anyone else, viewers included."""
    membership = membership_or_404(user, key)
    if membership.role not in (ROLE_GM, ROLE_PLAYER):
        raise Http404
    return membership


def character_or_404(membership, pk, lock=False):
    """The character ``pk`` of the membership's game, if its user may change
    it (the GM, the player who plays it): 404 otherwise, an NPC for a player
    too. ``lock`` locks the row for the rest of the transaction."""
    characters = rules.visible(membership.game, membership.user, membership.role)
    if lock:
        characters = characters.select_for_update(of=("self",))
    character = characters.filter(pk=pk).first()
    if character is None or not rules.may_change(
        character, membership.user, membership.role
    ):
        raise Http404
    return character


def manual_rolls(game):
    """Which rolls the game makes with real dice ("none", "initiative",
    "all"), asked through the host's seam with one of the game's tables, and
    None for a game without tables, which shows no roll anyway."""
    table = api.tables(game).order_by("name", "pk").first()
    if table is None:
        return None
    return get_host().manual_rolls(table)


def rolls_offered(game):
    """The sheet's rolls the game allows: the initiative unless the players
    roll it with real dice, the d20 unless they roll everything so."""
    manual = manual_rolls(game)
    if manual is None or manual == "all":
        return set()
    if manual == "initiative":
        return {ROLL_D20}
    return {ROLL_INITIATIVE, ROLL_D20}


def card(character, user, is_gm):
    """What a character's card shows: who plays it, and whether ``user`` may
    open its sheet and change it. Only those see its health and condition."""
    mine = character.owner_id == user.pk
    return {
        "character": character,
        "played_by": (
            member_name(character.owner) if character.owner is not None else ""
        ),
        "mine": mine,
        "may_change": is_gm or mine,
    }


def cards(membership):
    """The cards of the game's characters that the member sees, by group:
    ``mine`` (a player's own), ``party`` (the player characters, for a
    player the others') and ``npcs`` (the GM's only)."""
    is_gm = membership.role == ROLE_GM
    user = membership.user
    groups = {"mine": [], "party": [], "npcs": []}
    characters = (
        rules.visible(membership.game, user, membership.role)
        .select_related("owner__game_account")
        .order_by(Lower("name"), "pk")
    )
    for character in characters:
        if character.is_npc:
            group = "npcs"
        elif character.owner_id == user.pk and not is_gm:
            group = "mine"
        else:
            group = "party"
        groups[group].append(card(character, user, is_gm))
    return groups


#: The characters the game dashboard's card shows before "All characters".
DASHBOARD_CHARACTERS = 4


def dashboard_context(membership):
    """What the game dashboard's characters card (``taflor_characters/dashboard_card.html``)
    needs, as ``{"characters": {...}}``: the first characters of the member (a player's own
    first, then the party, the GM's player characters, then the NPCs), how many there are, and
    the NPCs' count for the GM. None for a viewer, who has no characters."""
    if membership.role not in (ROLE_GM, ROLE_PLAYER):
        return None
    groups = cards(membership)
    shown = [*groups["mine"], *groups["party"], *groups["npcs"]]
    return {
        "characters": {
            "items": shown[:DASHBOARD_CHARACTERS],
            "count": len(shown),
            "more": max(0, len(shown) - DASHBOARD_CHARACTERS),
            "npcs": len(groups["npcs"]),
            "is_gm": membership.role == ROLE_GM,
        }
    }


@game_login_required
def character_list(request, game):
    membership = participant_or_404(request.user, game)
    groups = cards(membership)
    return render(
        request,
        "taflor_characters/list.html",
        {
            "game": membership.game,
            "is_gm": membership.role == ROLE_GM,
            "any": any(groups.values()),
            **groups,
        },
    )


@game_login_required
def new(request, game):
    membership = participant_or_404(request.user, game)
    game = membership.game
    is_gm = membership.role == ROLE_GM
    form = CharacterForm(
        request.POST or None,
        request.FILES or None,
        game=game,
        may_choose_owner=is_gm,
    )
    if request.method == "POST" and form.is_valid():
        values = {
            key: form.cleaned_data[key]
            for key in ("name", "health_max", "initiative_bonus")
        }
        values["health"] = values["health_max"]
        owner = form.cleaned_data.get("owner") if is_gm else request.user
        try:
            character = rules.create(
                game,
                request.user,
                owner=owner,
                picture=form.cleaned_data["image"] or None,
                **values,
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(
                request, _("%(name)s is ready.") % {"name": character.name}
            )
            return redirect("characters:list", game.key)
    return render(
        request,
        "taflor_characters/form.html",
        {"game": game, "form": form, "character": None},
    )


@game_login_required
def edit(request, game, pk):
    membership = participant_or_404(request.user, game)
    game = membership.game
    is_gm = membership.role == ROLE_GM
    if request.method != "POST":
        character = character_or_404(membership, pk)
        form = CharacterForm(instance=character, game=game, may_choose_owner=is_gm)
        return render(
            request,
            "taflor_characters/form.html",
            {"game": game, "form": form, "character": character},
        )
    character = None
    try:
        with transaction.atomic():
            # Locked, so a health change from the sheet or the table in
            # between isn't overwritten with the value read here.
            character = character_or_404(membership, pk, lock=True)
            form = save_character(request, character, game, is_gm)
    except Exception:
        if character is not None and character.image.name != picture_of(pk):
            # A new picture is stored before the rollback: it goes too.
            character.image.storage.delete(character.image.name)
        raise
    if form.is_valid():
        messages.success(request, _("Saved."))
        return redirect("characters:list", game.key)
    return render(
        request,
        "taflor_characters/form.html",
        {"game": game, "form": form, "character": character},
    )


def picture_of(pk):
    """The stored picture of the character ``pk``, "" without one."""
    name = Character.objects.filter(pk=pk).values_list("image", flat=True).first()
    return name or ""


def save_character(request, character, game, is_gm):
    """Save the edit form for ``character`` (locked), and let the tables
    know what changed once the transaction commits. Returns the form."""
    before = (character.name, character.image.name, character.owner_id)
    values_before = (character.health, character.health_max)
    form = CharacterForm(
        request.POST,
        request.FILES,
        instance=character,
        game=game,
        may_choose_owner=is_gm,
    )
    if form.is_valid():
        character = form.save(commit=False)
        character.clamp()
        character.save()
        if (character.health, character.health_max) != values_before:
            sync.values_changed_on_commit(character.pk)
        if (character.name, character.image.name, character.owner_id) != before:
            sync.after_commit(lambda: shown_changed(character.pk, before[0]))
        if character.image.name != before[1] and before[1]:
            forget_file(character.image.storage, before[1])
    return form


def shown_changed(pk, old_name):
    """After the commit: the tables show the character ``pk`` as it is
    stored now, its tokens with its new name if it was ``old_name`` before."""
    character = Character.objects.get(pk=pk)
    if character.name != old_name:
        sync.renamed(character, old_name)
    sync.shown_changed(character)


def forget_file(storage, name):
    """Delete the file ``name`` once the transaction commits: the old
    picture of a character."""
    sync.after_commit(lambda: storage.delete(name))


@game_login_required
def delete(request, game, pk):
    membership = participant_or_404(request.user, game)
    game = membership.game
    if request.method != "POST":
        character = character_or_404(membership, pk)
        return render(
            request,
            "taflor_characters/delete.html",
            {"game": game, "character": character},
        )
    with transaction.atomic():
        character = character_or_404(membership, pk, lock=True)
        ref, name, image = character.ref, character.name, character.image
        character.delete()
        sync.removed(ref, game.pk)
        if image.name:
            forget_file(image.storage, image.name)
    messages.success(request, _("%(name)s is deleted.") % {"name": name})
    return redirect("characters:list", game.key)


# --8<-- [start:sheet]
@game_login_required
@xframe_options_sameorigin
def sheet(request, game, pk):
    """The mini sheet: a narrow page for the table's panel, also fine on
    its own."""
    membership = participant_or_404(request.user, game)
    character = character_or_404(membership, pk)
    rolls = rolls_offered(membership.game)
    spec = initiative_spec(character)
    last_roll = request.session.pop(LAST_ROLL, None)
    if not isinstance(last_roll, dict) or last_roll.get("pk") != character.pk:
        last_roll = None
    return render(
        request,
        "taflor_characters/sheet.html",
        {
            "game": membership.game,
            "character": character,
            "condition_form": ConditionForm(initial={"condition": character.condition}),
            "initiative": spec,
            "roll_initiative": ROLL_INITIATIVE in rolls,
            "roll_d20": ROLL_D20 in rolls,
            "last_roll": last_roll,
            "is_gm": membership.role == ROLE_GM,
        },
    )


# --8<-- [end:sheet]


def d20_expression(character):
    return f"1d20{character.initiative_bonus:+d}"


def back_to_sheet(game, character):
    return redirect("characters:sheet", game.key, character.pk)


# --8<-- [start:sheet_health]
@game_login_required
@xframe_options_sameorigin
@require_POST
def sheet_health(request, game, pk):
    membership = participant_or_404(request.user, game)
    step = HEALTH_STEPS.get(request.POST.get("step", ""))
    if step is None:
        return HttpResponseBadRequest()
    with transaction.atomic():
        character = character_or_404(membership, pk, lock=True)
        character.health = max(0, character.health + step)
        character.clamp()
        character.save(update_fields=["health"])
        sync.values_changed_on_commit(character.pk)
    return back_to_sheet(membership.game, character)


# --8<-- [end:sheet_health]


@game_login_required
@xframe_options_sameorigin
@require_POST
def sheet_condition(request, game, pk):
    membership = participant_or_404(request.user, game)
    form = ConditionForm(request.POST)
    if not form.is_valid():
        return HttpResponseBadRequest()
    with transaction.atomic():
        character = character_or_404(membership, pk, lock=True)
        character.condition = form.cleaned_data["condition"]
        character.clamp()
        character.save(update_fields=["condition"])
        sync.values_changed_on_commit(character.pk)
    return back_to_sheet(membership.game, character)


# --8<-- [start:sheet_roll]
@game_login_required
@xframe_options_sameorigin
@require_POST
def sheet_roll(request, game, pk):
    """Roll on the server through the app's dice system, and show the roll
    at every table of the game on the character's token. An initiative roll
    is entered for each of the character's tokens in a combat that has none
    yet. A typed roll (``expression``) takes what the dice log takes."""
    membership = participant_or_404(request.user, game)
    game = membership.game
    character = character_or_404(membership, pk)
    what = request.POST.get("roll")
    if what not in (ROLL_INITIATIVE, ROLL_D20, ROLL_TYPED):
        return HttpResponseBadRequest()
    # A typed roll comes with the d20: both are the player's own rolls.
    if (ROLL_D20 if what == ROLL_TYPED else what) not in rolls_offered(game):
        raise PermissionDenied
    is_initiative = what == ROLL_INITIATIVE
    bonus = f"{character.initiative_bonus:+d}"
    if is_initiative:
        spec = initiative_spec(character)
        expression, description, label = spec.expression, spec.label, spec.label
        header = _("Initiative")
    elif what == ROLL_D20:
        expression, description = d20_expression(character), ""
        label = _("1d20%(bonus)s") % {"bonus": bonus}
        header = _("d20 roll")
    else:
        # The field takes ROLL_MAX_LENGTH characters. A longer POST isn't a roll either, and its
        # error repeats no more than that.
        expression = request.POST.get("expression", "").strip()[: ROLL_MAX_LENGTH + 1]
        description, label, header = "", expression, _("Roll")
    try:
        if len(expression) > ROLL_MAX_LENGTH:
            raise ValueError(expression)
        plan = DICE.parse(expression)
    except ValueError:
        # Only a typed roll can be one the dice don't take.
        messages.error(
            request,
            _("%(roll)s isn't a roll. Try 1d20+3, 2d6 or 4d6kh3.")
            % {"roll": Truncator(expression).chars(ROLL_ECHO_LENGTH) or "…"},
        )
        return back_to_sheet(game, character)
    result = DICE.evaluate(plan, {}, random.SystemRandom())
    # The dice log names the character and the roll, as for a roll at the table.
    api.broadcast_game_roll(
        game,
        result,
        request.user,
        name=character.name,
        header=header,
        description=description,
        actor=character.ref,
        record=True,
        initiative=is_initiative,
    )
    if is_initiative:
        enter_initiative(game, character, result.total)
    # The sheet shows it once, in place of a message, the dice a "kh"/"kl" drops struck out.
    dropped = set(result.detail.get("dropped", ()))
    request.session[LAST_ROLL] = {
        "pk": character.pk,
        "label": str(label),
        "total": result.total,
        "dice": [
            {"value": die.value, "dropped": index in dropped}
            for index, die in enumerate(result.dice[:MAX_DICE_SHOWN])
        ],
        "more": len(result.dice) > MAX_DICE_SHOWN,
        "mark": next((mark for mark in ("crit", "fail") if mark in result.classes), ""),
    }
    return back_to_sheet(game, character)


# --8<-- [end:sheet_roll]


def enter_initiative(game, character, total):
    """``total`` as the initiative of each of the character's tokens in a
    combat of the game, where it has none yet (``keep_existing``)."""
    tokens = api.objects_with_source(character.ref).filter(table__game=game)
    for token in tokens.select_related("table"):
        try:
            api.set_initiative(token.table, token.pk, total, keep_existing=True)
        except api.ProtocolError:
            # Not in a combat at that table.
            continue
