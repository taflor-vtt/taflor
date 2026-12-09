"""The console script ``taflor`` of the standalone instance (SPEC §2.6): a front for the
management commands an operator needs, with the standalone settings unless
``DJANGO_SETTINGS_MODULE`` names others.

    taflor serve | migrate | createadmin | setup reset | doctor | backup
    taflor plugin install|list|update|remove|verify|link|enable|disable
    taflor extension install|remove|list|sync
    taflor safe-mode on|off|status
    taflor game export <key> | import <file> --gm <user>
    taflor manage <any Django command>   e.g. `taflor manage shell`

Each command has ``--help`` and exits non-zero when it fails.
"""

import os
import sys

COMMANDS = {
    "serve": "serve with hypercorn (prints the setup token while setup is open)",
    "migrate": "apply the database migrations",
    "createadmin": "create an instance administrator",
    "setup": "`setup reset` reopens the setup wizard, `setup status` shows its state, `setup apply` runs the unattended setup",
    "doctor": "check the instance and say how to fix what fails",
    "backup": "write the database and the uploads to <TABLE_DATA_DIR>/backups/",
    "plugin": "install and manage plugins: install, list, update, remove, verify, link, enable, disable",
    "extension": "install and manage server extensions: install, remove, list, sync",
    "safe-mode": "`safe-mode on|off|status`: every table without installed plugins",
    "game": "`game export <key>`, `game import <file> --gm <user>`: games as .taflor.zip",
    "manage": "run any Django management command",
}

#: The commands that run without the server extensions, whatever they do (see main).
SKIP_EXTENSIONS = {"safe_mode", "doctor"}

USAGE = (
    "usage: taflor <command> [options]\n\ncommands:\n"
    + "".join(f"  {name:<12} {text}\n" for name, text in COMMANDS.items())
    + "\n`taflor <command> --help` describes a command.\n"
)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in {"-h", "--help", "help"}:
        sys.stdout.write(USAGE)
        return 0 if argv else 2
    command, rest = argv[0], argv[1:]
    if command not in COMMANDS:
        sys.stderr.write(f"taflor: unknown command {command!r}\n\n{USAGE}")
        return 2
    if command == "manage":
        if not rest:
            sys.stderr.write("usage: taflor manage <Django command> [options]\n")
            return 2
        command, rest = rest[0], rest[1:]
    if command == "safe-mode":
        command = "safe_mode"
    if command in SKIP_EXTENSIONS or (
        command == "extension" and rest[:1] in (["sync"], ["list"])
    ):
        # Without the server extensions (ext_install.lockfile): these commands must work
        # while an extension stops Django's start, and the sync must not load what it replaces.
        os.environ["TAFLOR_EXTENSIONS_SKIP"] = "1"
    if command == "migrate" and "--noinput" not in rest and "--no-input" not in rest:
        rest = ["--noinput", *rest]
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "taflor_server.standalone.settings")
    from django.core.exceptions import ImproperlyConfigured
    from django.core.management import execute_from_command_line

    try:
        execute_from_command_line(["taflor", command, *rest])
    except ImproperlyConfigured as error:
        # A missing SECRET_KEY or a bad setting: the operator's to fix, no traceback needed.
        sys.stderr.write(f"taflor: {error}\n")
        return 1
    except SystemExit as exit:
        return (
            exit.code if isinstance(exit.code, int) else (0 if exit.code is None else 1)
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
