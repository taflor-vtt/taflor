#!/usr/bin/env python3
"""The submission service's Django commands: serve, migrate, check_submissions, poll_listings,
add_maintainer (README.md)."""

import os
import sys

if __name__ == "__main__":
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "registry_service.settings")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)
