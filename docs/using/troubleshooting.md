---
id: troubleshooting
summary: What to do when the connection drops, a table doesn't load or a plugin misbehaves, and which browsers work.
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Troubleshooting { #troubleshooting }

This page lists messages the table shows and what to do about them. Problems with the server
itself, such as a table that doesn't load for anyone, are for the instance admin ([Hosting
Taflor](../hosting/index.md)).

## The connection drops { #connection }

The status in the bar shows *Connection lost – reconnecting…* while the table tries to connect
again, which it does by itself. Changes you make meanwhile wait and go out when the connection is
back, and the bar says *Not connected – your changes will be sent on reconnect*.

A line can also die without the browser noticing, for example when a router goes away. The table finds
out by itself (since Taflor 1.9), usually within 40 seconds, and connects again. Changes you made in
those seconds may be missing afterwards, so look at them again.

If the status stays like that, check your own internet connection, then reload the page. The
list *At the table* ([The table](the-table.md#presence)) shows each person's connection quality,
so you can see whether one person has a problem or everyone has.

## "The table was updated" { #updated }

When the instance gets a new release, every open table reloads once by itself. While it can't
load the new version, the table says "Nothing can be changed here until it has reloaded" and
tries again on its own. *Reload now* tries at once. When the message says "Changes made while
the connection was down were not saved", make those changes again after the reload.

## "No access" { #no-access }

The table shows *No access to this table*, and its status says *No access*, when your account
isn't a member of the game or you are logged out.
Log in with the account the game master invited, or ask them for an invite
([Joining a game](joining.md)).

## Nothing can be changed { #read-only }

When the badge *View only* shows, you joined the game as a viewer. Viewers look and don't change
anything ([The table](the-table.md#modes)). To play, ask the game master for a player invite.

## A plugin is switched off { #plugin }

When a plugin breaks, the table switches it off on your page and says so, for example "The plugin
… caused too many errors and stays switched off until the page reloads". The rest of the table
keeps working. Reload the page to start the plugin again. If it keeps failing, tell your game
master, who can switch it off for the game ([Managing a game](managing-a-game.md#plugins)) and
tell the instance admin.

## The table is slow { #slow }

Switch off the expensive effects under *Settings* and *Performance* ([Your
settings](settings.md#performance)). That changes only your device.

## Browsers { #browsers }

The table is made for current versions of Firefox, Chrome, Edge and Safari, on computers, tablets
and phones. Taflor's automatic tests run in Chromium and Firefox. A phone works, but a larger
screen shows more of the table.
