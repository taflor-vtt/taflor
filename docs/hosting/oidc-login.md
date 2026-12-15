---
id: oidc-login
summary: "Letting people log in with their account at another site, such as PhaseSix: an OpenID Connect provider, its redirect URI, the client secret, who gets an account, and connected logins."
kind: how-to
since: 1.0.0
applies_to: pre-release
---

# OIDC login { #oidc-login }

An [instance](../glossary.md#instance) can offer logins at other sites next to the password, such
as "Log in with PhaseSix". The other site is an OpenID Connect provider, and Taflor uses the
authorization code flow with PKCE. This page sets one up. The provider has to offer OpenID Connect
Discovery at `<issuer>/.well-known/openid-configuration`, and it has to be reachable over HTTPS at
a public address: Taflor doesn't connect to addresses in private networks.

## Registering the instance at the provider { #register }

At the provider, register the instance as a client (some providers call it an application). It
needs:

- the grant type *authorization code*, with PKCE (`S256`),
- the redirect URI `https://<your instance>/auth/oidc:<name>/callback/`, where `<name>` is the
  name you give the provider in Taflor, such as `phasesix`,
- the scopes `openid`, and `profile` and `email` if the provider has them.

The redirect URI uses the instance's public address, `instance.public_url`
([Settings](settings-reference.md#instance-settings)). Set that first. Without it the address
follows the host the admin page was opened at, which may not be the one players use.

The provider then gives you a client ID. A public client, as PhaseSix registers it, has no secret.
A provider that gives you a client secret expects Taflor to send it with every login.

## Adding the provider on the Users screen { #users-screen }

On the *Users* screen under `/manage/`, *Add a provider* asks for:

| field | what |
|---|---|
| Name | lower-case letters, digits and hyphens, such as `phasesix`. It is part of the redirect URI and can't change later |
| Label | what the button says after "Log in with" |
| Issuer | the provider's issuer URL, such as `https://phasesix.org` |
| Client ID | the ID from the registration |
| Scopes | separated by spaces. `openid` is needed |
| A first login makes an account | see [Who gets an account](#accounts) |
| Offer this login | the button on the login and invite pages |

After saving, the provider's page shows the redirect URI to copy into the registration. The page
has no field for a client secret. Put it in the environment, as
`TAFLOR_AUTH_OIDC_<NAME>_CLIENT_SECRET` with the name in capitals and `_` for `-`, and restart:

```sh
TAFLOR_AUTH_OIDC_PHASESIX_CLIENT_SECRET=…
```

## Setting the provider in taflor.toml { #taflor-toml }

The operator file can set a provider instead ([taflor.toml](settings-reference.md#taflor-toml)).
It is then locked: the *Users* screen shows it and changes none of its fields. A client secret
may go into the file too, unless the environment variable sets one:

```toml
[auth]
methods = ["password", "game-account", "oidc:phasesix"]

[auth.oidc.phasesix]
label = "PhaseSix"
issuer = "https://phasesix.org"
client_id = "taflor-nordlicht"
scopes = ["openid", "profile", "email"]
create_accounts = false
```

`methods` decides which logins are offered. Without it the *Users* screen switches them, as
*Offer this login* on the provider's page. A provider the file doesn't name can still come from
the screen. A mistake in `[auth]` or in an `[auth.oidc.<name>]` section stops the start with the
file, the line and what is wrong.

## Who gets an account { #accounts }

A login at the provider finds its account by the provider's issuer and the person's ID there,
never by the e-mail address. When no account has it yet:

- With *A first login makes an account* off (the default), the login is refused, unless it
  follows an invite link.
- With it on, everyone with an account at the provider gets an account here at their first login.
- An [invite link](../glossary.md#invite-link) always makes the account and joins its game. The
  invite page offers the provider's button for that.

Either way the new account is an instance account, not a [game
account](../glossary.md#game-account). It has no password, takes its name from the provider's
profile (letters without accents, digits and `.@_-`, numbered when taken), and keeps the e-mail
address only when the provider confirms it. While `games.creators` is `users`, the default, every
instance account may create games ([Who may create games](users.md#creators)). So any game master
who sends an invite without a limit lets anyone at the provider make an account here that can
create games. Set `games.creators` to `admins` where that is too much.

## Connected logins { #connected }

Someone who has an account here already connects the provider's login to it on *Your logins*
(`/accounts/logins/`, *Account* in the bar at the top). The provider asks them to log in again
for that, so the login that gets connected is theirs. After that both work. They disconnect it
there as well, as long as they keep a way in: their password, or another connected login at a
provider that is on.

On the *Users* screen an instance admin sees each account's connected logins and removes one with
*Remove*. Connecting, disconnecting and every login write a row to the audit log, which names
the login method, such as `oidc:phasesix`.

Logging out ends the session on this instance only. The person stays logged in at the provider.

## When a login fails { #failures }

The person sees a short reason, such as "PhaseSix can't be reached at the moment". The log has
the details at level INFO, from the logger `taflor_server.standalone.accounts.oidc_views`, without
codes or tokens:

```text
OIDC oidc:phasesix: the discovery document names the issuer 'https://phasesix.org/', not 'https://phasesix.org'
```

Common causes:

- The issuer differs from the one in the discovery document, often by a trailing `/`. Copy it
  from the document.
- The token endpoint answers 400 or 401: a redirect URI that isn't registered exactly as the
  provider's page shows it, a wrong client ID, or a missing secret.
- The provider can't be reached: Taflor tries again after 30 seconds, not with every visitor.

Failed logins count towards the login's limit per address, as wrong passwords do: 9 within
15 minutes, then the address waits.
