---
id: first-table
summary: From nothing to a game with a table. Start the standalone image on your own computer, run the setup wizard, invite two players and play.
kind: tutorial
since: 0.8.0
applies_to: pre-release
---

# Your first table { #first-table }

This tutorial starts Taflor on your own computer, sets it up as its administrator, invites two
players into a game and plays a table with them. It takes about a quarter of an hour. On your
computer the two players are two more browser windows. For a group that plays over the internet,
the instance needs a server and a domain, which [Self-hosting](../hosting/operations.md) covers.
Everything else stays the same.

You need Docker Engine with Docker Compose 2.24 or later, and a browser.

## Start the instance { #start }

1. Make an empty directory and put Taflor's `compose.yaml` into it:

    ```sh
    mkdir taflor && cd taflor
    curl -fsSLO https://lorebase.eu/taflor/taflor/raw/tag/0.8.0/compose.yaml
    ```

2. Write the settings into an `.env` file next to it. The two secrets are random strings:

    ```sh
    cat > .env <<EOF
    SECRET_KEY=$(openssl rand -base64 48)
    POSTGRES_PASSWORD=$(openssl rand -hex 24)
    ALLOWED_HOSTS=localhost
    TABLE_SECURE_COOKIES=false
    TAFLOR_VERSION=0.8.0
    EOF
    chmod 600 .env
    ```

    `TABLE_SECURE_COOKIES=false` lets the browser keep its login over plain HTTP, which is fine
    on your own computer and nowhere else.

3. Start Taflor and its database, and wait until both are healthy:

    ```sh
    docker compose up -d --wait
    ```

4. Read the setup token, which proves to the wizard that you run this instance:

    ```sh
    docker compose exec taflor cat /data/setup-token
    ```

## Run the setup wizard { #wizard }

Open `http://localhost:8000/`. Until setup is done, every page leads to the wizard.

1. Paste the setup token.
2. The checks should all say OK. If one fails, its hint says what to change.
3. Create your administrator account. You also lead the first game with it.
4. Give the instance a name. The public address is already filled in (`http://localhost:8000`),
   so keep it.
5. Keep game accounts switched on. They let a player join without an account on the instance.
6. The base plugins are listed: dice, markers, measurements, paths, table effects and more.
   Every table has them.
7. Name the first game and its first table, for example "The Drowned Bell" and "Harbour".
8. Create an invite link with the role "player". Copy it now, because the page shows it only once.
9. Finish. The wizard locks itself, and you land on your games.

## Invite two players { #invite }

One player joins with a game account, the other with an account of the instance. The second
account has to exist first:

1. Open `http://localhost:8000/admin/`, go to *Users* and *Add user*. Create "bea" with a password
   and save.

Now the two players follow the invite link. Use a private window for each, or another browser, so
that each has a login of its own.

2. Player A opens the invite link and fills in *Create a game account*: a name such as "Arno" and
   a password. Taflor creates the account, which works for this game only, and shows the game's
   page.
3. Player B opens the invite link, chooses *Log in*, logs in as "bea" and presses
   *Join The Drowned Bell*.

On the game's page you see the two players under *Members*. A game account logs in again on its
game's own login page, `http://localhost:8000/g/the-drowned-bell/login/`.

## Play { #play }

All three of you open the table "Harbour" from the game's page. The HUD at the bottom right shows
three coloured dots and "Connected".

A standalone game has simple characters, with a name, a picture, health, an initiative bonus and
a condition. They are made under *Characters* on the game's page, the NPCs by the game master and
the player characters by the game master or by each player, and the table offers them as tokens
([Integrating Taflor](../integrating/index.md) shows the app behind them).
This tutorial uses images, markers, notes and dice.

1. As the game master, choose *Add > Image, audio or video…* and pick a picture for Arno's
   character. It lands in the middle of the table, selected. In the panel on the right, tick
   *Controlled by: Arno*.
2. As Arno, drag the picture. The other two windows show it moving. Bea can't move it, because she
   doesn't control it.
3. As the game master, choose *Add > Dice* and click the d20 in the dice bag. Close the bag with
   Escape, point at the die and press R. Everyone sees it tumble and land on the same number.
4. As the game master, select the picture and tick *Hidden from players*. It disappears from both
   players' tables and stays on yours, dimmed. Untick it to show it again.

## Stop and start again { #stop }

`docker compose down` stops the instance and keeps its data in two Docker volumes.
`docker compose up -d` starts it again where you left off. `docker compose down -v` deletes the
data as well.

Before you invite a real group, read [Self-hosting](../hosting/operations.md): it covers HTTPS
behind a reverse proxy, backups and upgrades.
