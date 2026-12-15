---
id: joining
summary: Joining a game through an invite link, the two kinds of account, logging in and changing your password.
kind: how-to
since: 0.8.0
applies_to: pre-release
---

# Joining a game { #joining }

You join a [game](../glossary.md#game) through an [invite link](../glossary.md#invite-link) that
its game master sends you. The link opens a page of the Taflor [instance](../glossary.md#instance)
the game runs on. This page describes the standalone server. A site that has Taflor built in may
handle accounts its own way.

## Two kinds of account { #accounts }

A Taflor instance has two kinds of account:

| account | logs in | can |
|---|---|---|
| account of the site | on the site's login page, `/accounts/login/` | join any number of games, and create games of its own if the instance allows it |
| [game account](../glossary.md#game-account) | on its game's login page, `/g/<game>/login/` | play in the one game it was created for |

The instance admin creates accounts of the site. A game account needs no admin: you create it
yourself on the invite page, with a name and a password. It suits a player who wants to join one
game without signing up to the site. The admin decides whether the instance offers game accounts.

## Following an invite link { #invite }

The invite page is titled "Invite to" and the game's name, and says the role you join with:
player or viewer. What you can do there depends on whether you are logged in.

![The invite page of a game, with creating a game account and logging in](img/joining-invite.webp)

If you are logged in with an account of the site, click *Join* and the game's name. You become a
member and land on the [game page](games.md#game-page).

If you aren't logged in, the page offers two ways in:

- Under *Create a game account*, enter a *Name*, a *Password* and the *Password again*, then click
  *Create account and join*. The name may contain letters, digits and the characters `@ . + - _`,
  at most 64 characters. You are logged in at once and land on the game page, which says *You
  joined* and the game's name.
- Under *I have an account*, *Log in* takes you to the login page and back to the invite. A link
  below it logs you in with a game account of this game instead.

The page "This invite no longer works" means the link has expired, has been used as often as the
game master allowed, or was revoked. Ask the game master for a new link.

If you are logged in with a game account of another game, the invite page asks you to log out
first. A game account whose membership the game master removed can't join its game again through
an invite.

## Logging in { #login }

An account of the site logs in at `/accounts/login/`, on the page *Log in*. If the instance can
send mail, the page has a link *Forgot your password?*, which sends a link to set a new password.
Without mail, ask the instance admin.

A game account logs in on its game's login page, *Log in to* and the game's name, at
`/g/<game>/login/`. Bookmark it after your first visit. When you open the game's page without
being logged in, Taflor sends you there. A table opened without being logged in shows *No access
to this table* instead, so log in first. A link at the bottom of the game's login page leads to the
login of the site, for an account of the site.

![The login page of a game, for its game accounts](img/joining-game-login.webp)

*Log out* is in the bar at the top of every page except the table. An account of the site also has
*Account* there, with the logins it can use and *Change password*. A game account has *Change
password* in the bar itself.

## Changing your password { #password }

*Change password* opens the page *Change password*: for a game account from the bar at the top, at
`/g/<game>/password/`, for an account of the site from its *Account* page, at
`/accounts/password_change/`. Enter the current password and the new one twice. Your other
sessions then have to log in again.

A game account has no password reset by mail. If you forget its password, ask the game master:
they set a new one on the game page and tell it to you ([Games](games.md#account-password)).
Change it afterwards on your password page.
