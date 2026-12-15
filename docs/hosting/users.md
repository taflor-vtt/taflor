---
id: users
summary: Instance accounts and game accounts, instance admins, who may create games, the Users screen, sessions and passwords.
kind: how-to
since: 0.8.0
applies_to: pre-release
---

# Users and sign-in { #users }

A standalone instance has two kinds of account. An instance account belongs to the instance and
can join any game it is invited to. A [game account](../glossary.md#game-account) belongs to one
game only, and a player makes it themselves on the game's invite page. [Joining a
game](../using/joining.md) describes both from the player's side.

## Instance accounts { #instance-accounts }

The first instance account is the instance admin from the setup wizard ([The first
start](first-start.md)). More come from three places:

- *Add account* on the [Users screen](#users-screen), with a name, an optional e-mail address
  and a password that meets the [password rules](#passwords). The account is not an admin. The
  audit log records who made it.
- the Django admin at `/admin/`: *Users* and *Add user*, with a name and a password.
- the command line, for another instance admin:

    ```sh
    docker compose exec taflor taflor createadmin <name>
    ```

Taflor has no sign-up page. Send the person their name and password, and the game master an
invite link for them. Where the instance offers a login at another site, such as PhaseSix, an
invite link or a first login there makes the account as well ([OIDC login](oidc-login.md)).

## Instance admins { #admins }

An instance admin is a superuser, or an account with the permission `table.manage_instance`. Set
either in `/admin/` on the account's page. Instance admins see every screen under `/manage/`
([Management screens](management-screens.md)) and every game.

## Who may create games { #creators }

By default every instance account may create games under *Your games*. The instance setting
`games.creators` set to `admins` leaves that to the instance admins
([Configuration](configuration.md#instance-settings)). Game accounts never create games.

A game's creator leads it as its game master. A game master makes a member a second game master
on the game page ([Games](../using/games.md#roles)).

## Game accounts { #game-accounts }

Game accounts let a player join without an account on the instance. They are on by default. To
switch them off, clear *Game accounts: players make them on the invite page, for one game only*
on the *Users* screen, or leave `game-account` out of the instance setting `auth.methods`. Existing
game accounts then can't log in any more.

A game account logs in on its game's own login page, `/g/<game key>/login/`. It has no password
reset by mail: a game master of its game sets a new password on the game page
([Games](../using/games.md#account-password)), and the account's sessions end.

## The Users screen { #users-screen }

*Users* under `/manage/` lists the instance accounts with their roles, their last login and their
sessions. *Add account* makes another instance account, for instance admins only. Taflor refuses
a name that starts with `ga+`, because it keeps that for game accounts. *End all sessions* logs an
account out everywhere, and its open tables close within a few seconds. Where the instance keeps
its sessions in signed cookies, they can't be ended there and end when they expire.

Below the accounts, the screen lists the game accounts and the open invites of every game, for
game masters those of their own games. Invites are made on the game page, and players make their
game accounts themselves on the invite page.

For instance admins, *Sign-in methods* switches game accounts and the logins of server
extensions, and lists the OIDC providers with *Add a provider* ([OIDC login](oidc-login.md)). The
accounts list shows each account's logins at other sites, and *Remove* takes one away.

## Passwords { #passwords }

Every password has to pass the instance's rules: at least 8 characters, not a common password,
not only digits and not too close to the account's name. An instance account changes its password
at `/accounts/password_change/`, a game account at `/g/<game key>/password/`. A game account finds
*Change password* in the bar at the top of the pages, an instance account on its *Account* page.
An account made by an OIDC login has no password: *Your logins* (`/accounts/logins/`) shows how it
logs in. When an instance account has lost its password:

- with mail set up, the login page offers *Forgot your password?* ([Mail for the password
  reset](configuration.md#mail)).
- without mail, an instance admin sets a new one:

    ```sh
    docker compose exec taflor taflor manage changepassword <name>
    ```
