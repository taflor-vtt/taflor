"""``taflor safe-mode on|off|status``: every table without installed plugins (SPEC §10.11)."""

from django.core.management.base import BaseCommand, CommandError

from taflor_server.installs import audit
from taflor_server.installs.policy import policy
from taflor_server.standalone.models import InstanceSetting, instance_setting_lock

KEY = "security.safe_mode"


class Command(BaseCommand):
    help = (
        "`safe-mode on` disables every installed (non-bundled) plugin on every table, at once "
        "and without changing any game. `safe-mode off` brings them back. The management "
        "pages keep working. TABLE_SAFE_MODE or taflor.toml override what this sets."
    )

    def add_arguments(self, parser):
        parser.add_argument("state", choices=("on", "off", "status"))

    def handle(self, *args, state, **options):
        if state != "status":
            lock = instance_setting_lock(KEY)
            if lock is not None:
                raise CommandError(
                    f"{lock} sets safe mode, so change it there and restart.",
                    returncode=1,
                )
            value = state == "on"
            InstanceSetting.objects.update_or_create(key=KEY, defaults={"value": value})
            audit.record("setting.change", target=KEY, detail={"value": value})
        on = policy().safe_mode
        if on:
            self.stdout.write(
                "Safe mode is on: every table runs with the bundled plugins only."
            )
        else:
            self.stdout.write(
                "Safe mode is off: the games' installed plugins load again."
            )
