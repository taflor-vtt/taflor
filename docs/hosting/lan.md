---
id: lan
summary: "Playing in a local network: one computer runs Taflor with Docker Compose, and the players open it from their own devices over plain HTTP."
kind: how-to
since: 1.1.0
applies_to: pre-release
---

# In a local network { #lan }

For a game night at one place, one computer runs Taflor and the players join from their laptops
and tablets in the same network. You need no domain and no TLS. Passwords and sessions then
travel unencrypted, so do this only in a network you trust, such as your home network, and not
in a café's Wi-Fi.

## The address { #address }

The players need an address of the computer that runs Taflor which stays the same during the
evening:

- its IP address in the network, such as `192.168.1.20` (`ip -4 addr` on Linux, the network
  settings on macOS and Windows). Many routers can reserve an address for a device, so it keeps
  it.
- or its name, where the network resolves names, such as `gamebox.local` or `gamebox.fritz.box`.

The examples below use `192.168.1.20`.

## Install { #install }

As in [Try it on your own computer](docker.md#local), with two more lines in `.env` and the
computer's address in `ALLOWED_HOSTS`:

```sh
mkdir taflor && cd taflor
curl -fsSLO https://lorebase.eu/taflor/taflor/raw/tag/1.10.0/compose.yaml
cat > .env <<EOF
POSTGRES_PASSWORD=$(openssl rand -hex 24)
TAFLOR_VERSION=1.10.0
TAFLOR_BIND=0.0.0.0
ALLOWED_HOSTS=192.168.1.20,localhost
TABLE_SECURE_COOKIES=false
TAFLOR_INSTANCE_PUBLIC_URL=http://192.168.1.20:8000
EOF
chmod 600 .env
docker compose up -d --wait
```

- `TAFLOR_BIND=0.0.0.0` publishes the port on every network of the computer, not only on
  `localhost`.
- `ALLOWED_HOSTS` lists every name and address the players and you type. Taflor answers 400 to
  any other, including `127.0.0.1` when the list doesn't name it.
- `TABLE_SECURE_COOKIES=false` lets the browsers keep the login over plain HTTP. Without it every
  login on `http://192.168.1.20:8000/` ends back on the login page, because browsers keep such
  cookies over plain HTTP only for `localhost`.
- `TAFLOR_INSTANCE_PUBLIC_URL` is the address the players open. The setup wizard shows it as set,
  and the invite links of the wizard use it.

Then open `http://192.168.1.20:8000/` and follow [The first start](first-start.md), or add the
variables of the [unattended setup](unattended.md) to `.env` and skip the wizard.

A firewall on the computer has to let the players' devices reach port 8000. `TAFLOR_PORT=8080`
in `.env` takes another port. The address in `ALLOWED_HOSTS` stays the same, and the public
address names the new port.

## Players join { #join }

Create an invite link on the game's page and send it to the players, for example in your group
chat. Each player opens it on their own device and creates a game account there ([Joining a
game](../using/joining.md)). The link names the address the page was opened with, so create it
on `http://192.168.1.20:8000/`, not on `localhost`.

## After the evening { #after }

`docker compose down` stops Taflor and keeps the games. `docker compose up -d` starts it again
next time. When the computer gets another address, change `ALLOWED_HOSTS` and
`TAFLOR_INSTANCE_PUBLIC_URL`, then start it again.
