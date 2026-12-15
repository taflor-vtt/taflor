---
id: combat
summary: "The combat tracker: adding tokens, rolling or entering initiative, rounds and turns."
kind: how-to
since: 0.2.0
applies_to: pre-release
---

# Combat { #combat }

The combat tracker keeps the turn order of a fight. It lists the tokens taking part, sorted by
initiative, shows whose turn it is and counts the rounds. It appears at the top of the table as
soon as the first token joins, and everyone at the table sees it.

## Starting a combat { #start }

1. Select the tokens that take part. Right-click one of them and choose *Add to combat*. Players
   can add the tokens they control the same way.
2. Roll initiative. *Roll initiative* in a token's context menu rolls for the selected tokens,
   and the dice button at a token's entry in the tracker rolls for that token. The game master's
   *Roll for all NPCs* rolls for every token that no player controls.
3. Players get a message *Roll for initiative* at the bottom of their screen, with *Roll* for each
   of their tokens and *Roll all*.
4. The game master clicks *Start round*.

The combat also starts by itself when the last token without an initiative gets one. Until the
start, the tracker lists the tokens in the order they joined. After it, the order is by
initiative, highest first. On the standalone server, initiative is 1d20 plus the character's
initiative bonus ([Characters](characters.md)), and Taflor breaks a tie at random when the token
joins.

Every initiative roll shows like any other roll and goes into the [dice log](dice.md#dice-log).
An initiative rolled from the character's [mini sheet](characters.md#sheet) counts too.

## Entering initiative by hand { #enter }

*Enter initiative* in the context menu, or the button # at a token's entry in the tracker, takes a
number instead of a roll, for a group that rolls real dice. In a game set to roll initiative with
real dice, the tracker shows number fields from the start, with the hint "Roll your dice and enter
the result".

## Turns and rounds { #turns }

The tracker marks the active token, and players see *Your turn* when it is one of theirs.

![The combat tracker in round 1](img/combat-tracker.png)

- *Next* (▶) hands the turn to the next token. Past the last one, a new round begins.
- *Back* (◀) goes one turn back.
- The game master can click the picture of any token in the tracker to make it active.

The player whose token is active ends the turn with *Done*.

A token that joins later is sorted in once it has an initiative. A token that is removed from the
combat, or deleted from the table, hands its turn on to the next one.

## Hidden tokens { #hidden }

Players don't see hidden tokens in the tracker. When a hidden token has its turn, players see
*GM's turn*. Its initiative roll still shows, but the dice don't fly to its secret position.

## Ending a combat { #end }

*Remove from combat* in the context menu takes single tokens out. *End combat* (×) in the tracker
ends the whole combat and closes the tracker.
