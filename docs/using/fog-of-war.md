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
even behind a wall drawn on the map.

## Switching it on { #setup }

Fog of war belongs to one battlemap. Select the map, and in the panel *Battlemap* on the left of
the table:

1. Make sure *Show grid* is on. Fog of war needs the grid.
2. Tick *Fog of war*. The map is covered, except around the players' tokens on it.
3. Choose a *Fog look*.
4. Set the *Reveal range*, in the map's unit. The default is 6 cells, so with 1 m per cell the
   field shows 6, with 1.5 m 9.

## What reveals the fog { #revealing }

The tokens of player characters reveal the fog: around where they are placed, and along the whole
way they are dragged. A long drag clears the corridor it crossed.

NPC tokens, tokens without a character and hidden tokens reveal nothing. So the game master can
move NPCs through the fog without giving anything away.

## What the fog hides { #hiding }

The fog hides from players what only the game master controls: NPC tokens, and the game master's
notes, images, measurements, paths and 3D objects. The players' own tokens, everything a player
draws or places, and maps are never hidden.

Tokens and dice count as in the fog when their middle lies in it. Every other object is hidden as
soon as any part of it reaches into unexplored ground, and stays hidden until all of it is
explored. A part that reaches beyond the edge of the map doesn't count. So a road the game master
draws into the dark stays hidden until the players have explored all of it. To show it earlier,
give a player control of it ([What players may do](player-permissions.md#controlled-by)), or draw
it on a map without fog.

![A player's view: only the ground around the player characters is explored](img/fog-player.png)

![The game master's view of the same map, with the fog at half strength](img/fog-gm.png)

A hidden object never reaches the players' browsers, just like an object hidden with *Hide from
players*. When it comes out of the fog, it appears. This holds while the game master drags
something, too: the players don't see it go into the fog. For them it disappears as soon as the
drag reaches unexplored ground, and comes back if the drag leaves it again.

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
