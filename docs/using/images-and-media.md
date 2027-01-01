---
id: images-and-media
summary: Putting images, audio and video on the table, playing media for everyone, showing a picture large, and adding from the library.
kind: how-to
since: 0.1.0
applies_to: pre-release
---

# Images and media { #images-and-media }

The game master puts pictures, maps, music and video on the table. Images lie on the table like
any other [object](../glossary.md#object). Audio and video play for everyone at the same time.
This page also covers the [showcase](../glossary.md#showcase), which shows one picture large on
every screen, and the [library](../glossary.md#library), from which the game master adds prepared
content. Only the game master adds images, audio and video.

## Adding files { #upload }

1. Click *Add*, then *Image, audio or video…*.
2. Your computer's file dialog opens. Choose one or more files.
3. The dialog *Add to the table* shows them. Check the *Name* of each. It is filled in from the
   file name.
4. To prepare something in secret, tick *Hide from players*. It holds for all files in the dialog.
5. Click *Add*.

![The dialog Add to the table with a picture chosen](img/images-upload.png)

Faster ways to the same dialog: drag files from your computer onto the table, or paste a picture
with ++ctrl+v++. A dropped file lands where you drop it.

| type | formats |
|---|---|
| images | PNG, JPEG, GIF, WEBP |
| audio | MP3, OGG, WAV, WEBM, M4A, AAC, FLAC |
| video | MP4, WEBM, OGV |

The dialog only opens where the game has a library that can keep content, as on the standalone
server. On a site without one, files go on the table at once, and everyone sees them.

A file may be up to 50 MB, unless the server's operator has set another limit. An image may have up
to 64 megapixels.

Taflor stores an image exactly as you upload it, with two exceptions. An image with more than 4096
pixels on its longest side is scaled down to that size, and an image that says in its EXIF or XMP
data that it is rotated or mirrored, as photos from a camera often do, is turned upright. In both
cases Taflor writes a new file, and additional data that another program saved in the image is lost.
Animated images always stay as they are.

Where the game has a library that keeps pictures, the dialog offers *Keep in* and the library's
name, to keep the image there as well as putting it on the table. The dialog remembers your
choice on this device. On the standalone server that library is *Characters*: the dialog shows
*Keep in Characters* with the choices *Character* and *Don't keep*, and starts with *Don't keep*,
since most pictures are maps and handouts. Choose *Character* to turn a picture into an NPC as
well.

## Images { #images }

You move, resize and rotate an image like any object. In the [inspector](the-table.md#inspector)
the game master gives it an *Animated effect* or a *Frame* ([Decorating the
table](decorating.md)). *Use as battlemap* turns an image into a map with a grid
([Battlemaps](battlemaps.md)).

New images are visible to everyone, unless you tick *Hide from players* in the
[upload dialog](#upload). Show a hidden image with *Show to players* when the moment comes.

Hide a secret image when you upload it. If you hide it later, the players' browsers have already
received it, and the address of its file still works for whoever has it.

### Replacing the file { #replace }

When you have a new version of a picture, for example a map you exported again from your map
program, you don't have to set it up anew:

1. Right-click the image or battlemap and choose *Replace file…*.
2. Choose the new picture. You can also drop it onto the dialog or paste it with ++ctrl+v++.
3. Click *Replace*.

Everything else stays: position, size, rotation, layer, name, whether players see it, the grid,
the fog of war and what the players have explored. Everyone who sees the image gets the new
picture at once. The old file is deleted, and copies you made of the image keep theirs. There is no
undo, so keep the old picture if you may want it back.

If the new picture has a different aspect ratio, the dialog says so. The width and the top left
corner then stay where they are, and the height changes. The grid and the tokens keep their places,
and a part that the new picture adds at the bottom starts unexplored. Check whether the grid
and the fog still fit the picture.

A shorter map can leave objects outside it that were in the fog before. Taflor hides them from the
players, as with *Hide from players*, so that replacing the file reveals nothing. Show them again
when you want the players to see them.

While the game is being exported, the file can't be replaced. Try again when the export is done.
Available since 1.10.

## Audio and video { #media }

Audio and video play for everyone at the same time. The game master's controls are *Play*,
*Pause*, *Stop*, *Loop* and *Volume*, and *Position* to jump within the track. Each change reaches
everyone at the table.

Everyone has two controls of their own, which change only what they hear: *My audio volume* and
*Mute for me*.

Browsers play no sound on a page before the visitor has clicked into it. If a track starts before
you clicked anything, the bar shows *Click to enable sound*.

## Showing a picture to everyone { #showcase }

The showcase shows one picture large on every screen, over the table. The game master opens it
with *Show image to everyone* in the context menu of a token, or with the picture button next to a
character in the token picker. It shows the character's whole picture, not just the round token.

An image on the table has *Show image to everyone* too, in its context menu and in the inspector.
It works only for an image the players see already. A hidden image, one in or under unexplored
[fog of war](../glossary.md#fog-of-war) and a battlemap whose fog isn't explored everywhere stay
with the game master: show or reveal the image first. The inspector greys the button out and says
so. The showcase closes for everyone when you hide the image, it goes into the fog, you delete it
or it gets another file.

Each person can close the showcase for themselves with *Close*, ++esc++ or a click beside the
picture. It stays closed for them until the game master shows another picture. The game master
also has *Hide for everyone*.

## The library { #library }

*Add* and *From the library* opens the game's libraries, with a tab for each when there are
several. On the standalone server there is one library, *Characters*, with the game's NPCs. A
system or a site with Taflor built in can offer more, such as handouts, locations or the foes of
an adventure.

![Add from the library, with the NPCs of the Characters library](img/images-library.png)

1. Search with *Search the library*, or open a folder.
2. Leave *Add hidden* on to add things hidden from players, which is the default. Players see them
   once you show them.
3. Click an entry to add it. For an NPC you can set how many to place, and the copies are
   numbered, such as "Goblin 1" and "Goblin 2".

While the game has no NPCs, *Characters* says that characters without a player show up there,
and links the characters page for the game master.

Taflor places what you add where it covers nothing else.

A picture on the table can go into a library the other way round. *Keep as Character…* in the
context menu or the inspector of an image turns it into a new NPC, with the image as its picture.
A [battlemap](../glossary.md#battlemap) doesn't offer it.
