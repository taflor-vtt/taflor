"""The image's HEALTHCHECK: asks the running process for /healthz (taflor_server.standalone.health).

Sends the first of ALLOWED_HOSTS as the Host, since Django refuses any other, and the forwarded
scheme a TLS proxy would send, so SECURE_SSL_REDIRECT behind a proxy doesn't redirect the probe.
Standard library only: it runs every 30 seconds and must not start Django.
"""

import http.client
import os
import sys


def host():
    for entry in os.environ.get("ALLOWED_HOSTS", "").split(","):
        entry = entry.strip().lstrip(".")
        if entry and entry != "*":
            return entry
    return "localhost"


def main():
    connection = http.client.HTTPConnection("127.0.0.1", 8000, timeout=4)
    try:
        connection.request(
            "GET", "/healthz", headers={"Host": host(), "X-Forwarded-Proto": "https"}
        )
        response = connection.getresponse()
        body = response.read(2000).decode(errors="replace")
    except OSError as error:
        print(f"no answer: {error}")
        return 1
    print(response.status, body)
    return 0 if response.status == 200 else 1


if __name__ == "__main__":
    sys.exit(main())
