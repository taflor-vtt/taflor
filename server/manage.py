#!/usr/bin/env python
"""Django's command-line utility for the standalone Taflor project."""

import os
import sys


def main():
    if sys.argv[1:2] == ["test"]:
        default = "taflor_server.testing.settings"
    else:
        default = "taflor_server.standalone.settings"
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", default)
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
