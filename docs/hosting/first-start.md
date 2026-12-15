---
id: first-start
summary: The setup wizard of a new instance, step by step, and how to run it again.
kind: how-to
since: 0.8.0
applies_to: pre-release
---

# The first start { #first-start }

Until its setup is done, every page of a new instance leads to the setup wizard at `/setup/`.
Only `/healthz`, the static files and the uploads answer as usual, and the API answers 503. The
wizard creates the instance admin account and stores the instance's name, address and sign-in
methods. To start an instance that is set up already, without the wizard, use the [unattended
setup](unattended.md).

## The setup token { #token }

The wizard first asks for the setup token. It proves that you run the instance. Taflor printed it
to its log on the first start and wrote it to `setup-token` in the data directory:

```sh
docker compose exec taflor cat /data/setup-token
```

After ten wrong tokens from one address, the wizard refuses every further wrong token for 15
minutes. The right token always works.

## The steps { #steps }

The wizard lists its nine steps in a rail beside the current one, with a tick on each step that is
done and a bar for the progress. On a phone the rail is a row of squares above the step. From the
third step on, *Back* returns to the step before, so you can correct the account or the instance's
settings before you finish.

1. Paste the setup token.
2. The wizard runs the checks of `taflor doctor`: database, migrations, data directory, disk and
   Redis, with a hint for each problem. A failing check holds the wizard until it is fixed.
3. Create the instance admin account. Its password has to pass the same rules as every password of
   the instance. If an instance admin exists already, from `taflor createadmin` or because the
   wizard was reopened, you sign in with that account instead.
4. Name the instance and enter its public address, its default language and its time zone. The
   address has to be one of `ALLOWED_HOSTS`. Invite links use it, and so does the link in a
   password reset mail.
5. Choose the sign-in methods. The password login is always on. Game accounts can be switched off
   ([Users and sign-in](users.md#game-accounts)).
6. The wizard lists the bundled plugins. Every new game has them, and a game master can switch
   them off for their game.
7. Create the first game and its first table, or skip that step. You lead the game. The table
   starts with two welcome notes ([Creating a table](../using/games.md#new-table)).
8. Create an invite link to that game, as on the game's page. The page shows the link once:
   copy it before you go on. A reload or the way back shows the invite without the link, and
   Taflor keeps only a fingerprint of it. When the link is lost, create a new one on the game's
   page later.
9. Finish. The wizard locks itself, the setup token is deleted and `/setup/` answers 404.

The wizard stores its values as [instance settings](configuration.md#instance-settings) in the
database. A setting that is set in the environment or in `taflor.toml` shows as set by the operator
and keeps that value.

The pages show times, such as the end of an invite link, in the instance's time zone, in the
format of the page's language. The pages follow the browser's language. The default language
applies when the browser asks for none that Taflor has, French say. The database and the logs keep
UTC.

## Running the wizard again { #reset }

To change the instance's address or name later, run the wizard again:

```sh
docker compose exec taflor taflor setup reset
```

It prints a new token. A running instance shows the wizard again within 30 seconds. Wizard sessions
started with the old token end. The reopened wizard asks you to sign in with an existing
instance admin account. If nobody knows its password any more, create another one with
`docker compose exec taflor taflor createadmin <name>`.

## Next steps { #next }

After the wizard, the start page *Your games* shows the first game, if you created one. As the
instance admin you also see the server's state and the installed systems and plugins there, and
*Management* leads to the management screens ([Management screens](management-screens.md#home)).

- Create the accounts of your players, or let them join with game accounts ([Users and
  sign-in](users.md)).
- Set up mail for the password reset ([Configuration](configuration.md#mail)).
- Set up backups ([Backup and restore](backup.md)).
- Hand the game master [Getting started](../using/index.md).
