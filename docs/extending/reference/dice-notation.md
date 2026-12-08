---
id: dice-notation
summary: "The declarative dice of a system plugin: the expression syntax, exploding, keeping and counting successes, references to an actor's data, result classes, named rolls and the initiative roll."
kind: reference
since: 0.11.0
applies_to: pre-release
---

# Dice notation { #dice-notation }

A [system](../../glossary.md#system) plugin describes its dice in the manifest's `dice`, and the
server and the browser read that description alike. Its schema is `dice/v1.json` in
`@taflor/protocol`, served at `https://taflor.org/schemas/dice/v1.json`. [Systems](../systems.md#dice-spec)
explains it with an example.

## Expressions { #expressions }

An expression is one dice term followed by any number of whole-number modifiers, up to 200
characters. Spaces are not allowed inside a part, and one space is allowed between the parts.

| part | meaning |
|---|---|
| `NdS` | N dice with S sides. N is 1 to 100 and may be left out for 1, S is 2 to 9999. `w` and `W` work in place of `d`, as in German |
| `!` | exploding: a die that shows S rolls again and adds, at most 10 extra rolls per die |
| `khK`, `klK` | keep the K highest or lowest dice. A die counts with its explosions |
| `>=T` | count the dice at or above T, each exploded roll on its own. The count is the result |
| `+M`, `-M` | add or subtract M, up to 4 digits. Modifiers add to the sum, or to the count |

The parts come in this order: term, `!`, keep, count, modifiers. Examples: `d20`, `2d6+1`,
`4d6kh3`, `3d10>=8`, `1d6!`, `2d20kl1-2`.

A sheet or the dice tray may also roll a named roll as `@<name>`, with modifiers after it:
`@act+2` rolls the expression of the named roll `act` plus 2.

### References to an actor's data { #references }

Only the token mapping's `initiative` may name numbers of the actor's data in its modifiers, with a
JSON Pointer in `@{…}`: `2d6+@{/stats/cool}`. A pointer to nothing, or to a value that isn't a
whole number, counts 0. Every other expression has plain numbers, and a sheet adds what it reads
from its document itself.

## The spec { #spec }

| field | type | meaning |
|---|---|---|
| `explode` | boolean | every roll explodes, as if written with `!`. Default `false` |
| `success` | integer, 1 to 9999 | every roll counts the dice at or above this value, as if written with `>=T` |
| `classes` | list, at most 16 | classes of a roll by its result ([below](#classes)) |
| `rolls` | object, at most 64 | named rolls by short name: `{expression, label?}` |
| `initiative` | expression or `null` | how a token rolls initiative when its source names no expression of its own. Without it, initiative is entered by hand |

An expression's own `!` or `>=T` wins over `explode` and `success`.

## Classes { #classes }

A class is `{name, label?, total}`:

- `name`: lower case letters, digits and `-`, starting with a letter, at most 32 characters
- `label`: a text per language, such as `{"en": "Strong hit", "de": "Voller Erfolg"}`
- `total`: the range of the result, `{min?, max?}` with at least one of the two, both ends
  included. The result is the sum, or the count when the roll counts successes.

A roll gets every class whose range holds its result, in the order of the list. The first class
with a `label` is the line under the total in the dice tray and the dice log. The tray and the log
mark a roll with the first of `megacrit`, `crit`, `success` and `fail` that it has, in that order,
and pass other names on.

```json
"classes": [
  {"name": "fail", "label": {"en": "Miss"}, "total": {"max": 6}},
  {"name": "weak-hit", "label": {"en": "Weak hit, at a cost"}, "total": {"min": 7, "max": 9}},
  {"name": "success", "label": {"en": "Strong hit"}, "total": {"min": 10}}
]
```
