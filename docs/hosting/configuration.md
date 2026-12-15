---
id: configuration
summary: "Where settings come from: the .env file, the operator file taflor.toml, presets and instance settings, mail for the password reset, and outgoing connections."
kind: how-to
since: 0.8.0
applies_to: pre-release
---

# Configuration { #configuration }

A standalone instance takes its settings from three places. This page says which setting goes
where. [Settings](settings-reference.md) lists every one of them.

| place | holds | changed by |
|---|---|---|
| the environment (`.env` with Docker) | the process: secrets, database, proxy, number of processes | the operator, then a restart |
| the operator file `taflor.toml` | instance settings the operator fixes, and a preset | the operator, then a restart |
| the database | instance settings from the setup wizard and the management screens | the instance admin, at once |

## The environment { #environment }

With Docker, every variable goes into the `.env` next to `compose.yaml`
([Installing with Docker](docker.md)). Without Docker, it goes into the file systemd reads
([Installing without Docker](without-docker.md)). A change needs a restart:

```sh
docker compose up -d
```

A secret can come from a file instead, such as a Docker or Kubernetes secret: `SECRET_KEY_FILE`
names the file that holds `SECRET_KEY`, and the same works for the other secrets ([Secrets from
files](unattended.md#secret-files)).

## Instance settings { #instance-settings }

What the setup wizard and the management screens store about the instance, such as its name, its
address and the sign-in methods, are instance settings with dotted keys (`instance.name`). Taflor
reads each key from the first of these that sets it:

1. an environment variable, `TAFLOR_` and the key in capitals with `_` for each dot
   (`TAFLOR_INSTANCE_NAME=Nordlicht`)
2. `taflor.toml`, then the preset it names
3. the database (the setup wizard, the management screens)
4. the default

A key that the environment or the file sets is locked. The wizard and the screens show it as set
by the operator and offer no change. [Instance settings](settings-reference.md#instance-settings)
lists the keys.

## The operator file taflor.toml { #taflor-toml }

`taflor.toml` lies in the data directory (`/data/taflor.toml` in the image) and sets instance
settings in TOML, one table per section of their keys:

```toml
[instance]
name = "Nordlicht"
public_url = "https://table.example.org"

[plugins]
max_archive_mb = 20
```

Restart Taflor after a change. A mistake in the file stops the start and names the line, and
`taflor doctor` shows which keys the file sets.

### Presets { #presets }

A preset is a `taflor.toml` fragment that Taflor ships for one kind of instance. An instance that
you run for others starts from `hosted`, which allows only bundled plugins and plugins from a
catalogue, and no plugin with its own JavaScript:

```toml
[setup]
preset = "hosted"
```

The file's own keys override the preset. Everything the preset sets is locked like the file.

## Mail for the password reset { #mail }

Taflor sends mail for one purpose: the password reset of instance accounts. Without mail, an
account that lost its password needs an instance admin (`taflor manage changepassword <user>`).
Game accounts have no reset at all ([Users and sign-in](users.md#game-accounts)).

1. Add the mail server to the environment, with the sender address:

    ```sh
    EMAIL_URL=smtps://taflor%40example.org:password@mail.example.org?from=taflor@example.org
    ```

    `smtp://` uses STARTTLS on port 587, `smtps://` TLS on port 465. [Mail](settings-reference.md#mail)
    lists the forms. Percent-encode `@`, `:` and `/` in the user and password.
2. Make sure the instance knows its public address. The setup wizard stores it, or
   `TAFLOR_INSTANCE_PUBLIC_URL` sets it. The link in the mail points there.
3. Restart, then send a test mail:

    ```sh
    docker compose exec taflor taflor doctor --send-test-mail you@example.org
    ```

    It says whether the mail server took the mail, or what it refused and how to fix it.

The login page then offers *Forgot your password?* with a reset link by mail.

## Outgoing connections { #outgoing }

Plugin installs from GitHub, manifest URLs and catalogues, and the import of 3D objects, connect
straight to the host they fetch from. Taflor resolves the name once, checks that every address is
public and connects to exactly that address, so a DNS answer can't redirect it into the server's
own network. Taflor ignores `HTTPS_PROXY` and the other proxy variables, because a proxy would
resolve the name again. Where outgoing traffic has to pass a proxy, install plugins from a zip
upload or a folder instead.
