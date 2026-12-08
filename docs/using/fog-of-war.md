---
id: fog-of-war
summary: Switching on fog of war for a battlemap, how the players' tokens reveal it, its looks and range, and resetting it.
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Fog of war { #fog-of-war }

[Fog of war](../glossary.md#fog-of-war) covers the parts of a [battlemap](battlemaps.md) that the
players haven't explored yet. As the players move their tokens, the fog lifts around them and
stays lifted. There are no walls or lines of sight: a token reveals everything within its range,
also behind a wall drawn on the map.

## Switching it on { #setup }

Fog of war belongs to one battlemap. Select the map, and in the panel *Battlemap* on the left of
the table:

1. Make sure *Show grid* is on. Fog of war needs the grid.
2. Tick *Fog of war*. The map is covered, except around the players' tokens on it.
3. Choose a *Fog look*.
4. Set the *Reveal range*, in the map's unit. The default is 6 cells.

## What reveals the fog { #revealing }

The tokens of player characters reveal the fog: around where they are placed, and along the whole
way they are dragged. A long drag clears the corridor it crossed.

NPC tokens, tokens without a character and hidden tokens reveal nothing. So the game master can
move NPCs through the fog without giving anything away.

## What the fog hides { #hiding }

The fog hides from players what only the game master controls: NPC tokens, and the game master's
notes, images, measurements, paths and 3D objects. The players' own tokens, notes and paths are
never hidden, and neither are maps. An object counts as in the fog when its middle lies in the
fog. A long path whose middle lies in explored ground stays visible along its whole length.

![A player's view: only the ground around the player characters is explored](img/fog-player.png)

![The game master's view of the same map, with the fog at half strength](img/fog-gm.png)

A hidden object never reaches the players' browsers, just like an object hidden with *Hide from
players*. When it comes out of the fog, it appears.

The game master sees the fog at half strength and everything under it. Objects in the fog carry
a small cloud, whose tooltip says *In fog of war*.

## Looks { #looks }

*Fog look* chooses how the unexplored part looks: *Plain*, *Drifting mist*, *Clouds*, *Nameless
darkness*, *Star sprinkles*, *Uncharted*, *Ink wash*, *Frost*, *Arcane veil*, *Signal static*,
*Old sea chart* or *Deep water*. Most looks move slowly. Each person can switch the movement off
on their device in the *Performance* tab ([Your settings](settings.md#performance)).

## Resetting { #reset }

*Reset fog* covers the whole map again. The players' tokens on the map then reveal around them
anew.

Switching *Fog of war* off keeps what was explored. Switching it on again brings it back.
Copying the map, or removing it as a battlemap, starts the copy or the next battlemap with
nothing explored.
