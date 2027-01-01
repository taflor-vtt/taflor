---
id: unattended
summary: "Starting a configured instance without the setup wizard: the instance admin and the instance settings from the environment or taflor.toml, secrets from files, and the generated secret key."
kind: how-to
since: 1.1.0
applies_to: pre-release
---

# Unattended setup { #unattended }

An instance can start ready to use, without anyone clicking through the [setup
wizard](first-start.md). You put the first instance admin and the instance settings into the
environment, and the first start creates the instance admin and completes setup. There is no setup
token then, and `/setup/` answers 404. This suits a deployment from a script,
[Docker Swarm](swarm.md) and [Kubernetes](kubernetes.md).

## The variables { #variables }

| variable | what |
|---|---|
| `TAFLOR_ADMIN_USERNAME` | the first instance admin's name. Setting it asks for the unattended setup |
| `TAFLOR_ADMIN_PASSWORD` | its password. It has to pass the instance's password rules ([Passwords](users.md#passwords)) |
| `TAFLOR_ADMIN_PASSWORD_FILE` | instead of `TAFLOR_ADMIN_PASSWORD`: the path of a file that holds the password |
| `TAFLOR_ADMIN_EMAIL` | its e-mail address, optional |

What the wizard would ask for next are instance settings, which the environment sets anyway
([Instance settings](configuration.md#instance-settings)):

```sh
TAFLOR_ADMIN_USERNAME=ada
TAFLOR_ADMIN_PASSWORD_FILE=/run/secrets/taflor_admin_password
TAFLOR_INSTANCE_NAME=Nordlicht
TAFLOR_INSTANCE_PUBLIC_URL=https://table.example.org
TAFLOR_INSTANCE_LANGUAGE=de
TAFLOR_INSTANCE_TIME_ZONE=Europe/Berlin
TAFLOR_AUTH_METHODS=password,game-account
```

The same instance settings can go into [taflor.toml](configuration.md#taflor-toml) instead,
under `[instance]` and `[auth]`. A setting the environment or the file sets is locked: the
management screens show it as set by the operator and offer no change. A setting you leave out
keeps its default until you set it, with a variable, in the file or in the wizard after
`taflor setup reset`. Set `TAFLOR_INSTANCE_PUBLIC_URL` in any case: without it the password reset
by mail stays off ([Mail](configuration.md#mail)).

## What happens at the start { #start }

`taflor serve`, which the image runs, follows the variables after the migrations:

1. On a new instance, whose setup was never completed, it creates the instance admin and
   completes setup. When an instance admin of that name exists already, for example from
   `taflor createadmin`, it takes that one and needs no password. A wizard that was started but
   never finished counts as new: the variables finish it, also when the wizard had made another
   instance admin.
2. On every later start setup is completed already, and the variables change nothing. You can
   leave them in place. A password changed on the instance stays as it is, and another name in
   `TAFLOR_ADMIN_USERNAME` makes no second instance admin: use `taflor createadmin` for that.
3. A variable that can't be followed stops the start with a message that names it, and nothing
   is created: a password that fails the rules, a name that belongs to an account that isn't an
   instance admin, an e-mail address that isn't one, or `TAFLOR_ADMIN_USERNAME` without a
   password.

`taflor setup reset` opens the wizard again on purpose, also on an instance that was set up this
way. The variables don't close it again, the wizard does. Without `taflor serve`, for example
under another ASGI server, `taflor setup apply` does the same as the start, once.

Two containers that start at the same time, such as two replicas, agree on one instance admin:
one of them creates it, and the other finds setup completed.

## Secrets from files { #secret-files }

Docker and Kubernetes hand secrets to a container as files, such as `/run/secrets/<name>`. Every
variable below can take the path of such a file instead of the value: the same name with `_FILE`
at the end. `SECRET_KEY_FILE=/run/secrets/taflor_secret_key` reads the secret key from that file.

- `SECRET_KEY`, `DATABASE_PASSWORD`, `REDIS_URL`, `EMAIL_URL`
- `TAFLOR_ADMIN_PASSWORD`
- every instance setting's variable, such as `TAFLOR_PLUGINS_GITHUB_TOKEN`
- the client secrets of OIDC providers, `TAFLOR_AUTH_OIDC_<NAME>_CLIENT_SECRET`
- `POLY_PIZZA_API_KEY`, `SKETCHFAB_API_TOKEN`

A line break at the end of the file is dropped. Setting both the variable and its `_FILE`, or a
`_FILE` that names a file Taflor can't read, stops the start with a message.

## The secret key { #secret-key }

Django signs the sessions and the password reset links with the secret key. You choose where it
comes from:

- Set `SECRET_KEY` or `SECRET_KEY_FILE`. The key then lives where your other secrets live, and
  a new data volume doesn't change it.
- Leave both out. On the first start Taflor generates a key into `secret-key` in the data
  directory (`/data/secret-key` in the image), readable for its own user only, and uses it from
  then on. A start that crashed while it wrote the key leaves the file empty: the next start
  replaces it with a new key and says so in the log. End a file of your own there with a line
  break. Without one, Taflor takes the key only when it has at least 32 characters, because a
  shorter key without a line break looks cut off.

The generated key is not part of the archives of `taflor backup`, which hold the database and the
uploads ([Backup and restore](backup.md)). When it is lost, everyone has to log in again and
password reset links already sent stop working. Nothing else depends on it.

## With Docker Compose { #compose }

The `compose.yaml` of the release reads `.env` ([Installing with Docker](docker.md)). For an
unattended start, add the instance admin and the instance settings to it:

```sh
POSTGRES_PASSWORD=<the output of: openssl rand -hex 24>
ALLOWED_HOSTS=table.example.org
CSRF_TRUSTED_ORIGINS=https://table.example.org
TABLE_BEHIND_PROXY=true
TAFLOR_VERSION=1.13.0
TAFLOR_ADMIN_USERNAME=ada
TAFLOR_ADMIN_PASSWORD=<a password of at least 8 characters>
TAFLOR_INSTANCE_NAME=Nordlicht
TAFLOR_INSTANCE_PUBLIC_URL=https://table.example.org
```

`docker compose up -d` then starts an instance that is set up. Log in at
`https://table.example.org/` as `ada`. Once that worked, you can take the password out of `.env`.
The secret key is generated, since `.env` sets none.

To keep the passwords out of `.env`, use Compose's secrets. This `compose.override.yaml` next
to `compose.yaml` reads them from files in `secrets/`:

```yaml
services:
  taflor:
    environment:
      TAFLOR_ADMIN_PASSWORD_FILE: /run/secrets/admin_password
    secrets:
      - admin_password

secrets:
  admin_password:
    file: ./secrets/admin_password
```

Compose mounts the file at `/run/secrets/admin_password`. Give the file to the uid 10001 or make
it readable for it, since Taflor runs as that user. `POSTGRES_PASSWORD` stays in `.env`, because
`compose.yaml` passes it to both containers.
