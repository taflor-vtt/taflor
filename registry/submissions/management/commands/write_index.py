"""Write index.json from the database into REGISTRY_PUBLIC_DIR (submissions.index). Every
decision writes it too. The container runs it at each start, after the migrations, so a new
volume or a restored database gets its index back at once. While the database holds no listing
it writes nothing and leaves the file that is there.

``--check OLD`` writes nothing. It compares the index the database gives with OLD, a file or an
https URL (the old index at the cutover, from the backup), and prints the differences. Fields the
new index leaves out on purpose (signatures, expires, extensions, manifest, icon, media) are
listed once as dropped. It fails when a listing or version is in only one of them, or when a
version's sha256, size, tier or download differs, except for a download that moved from the old
mirror to the author's URL."""

import json
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from registry_tools import fetch
from submissions import index


class Command(BaseCommand):
    help = "Write the registry's index.json from the database, or compare it with an old index."

    def add_arguments(self, parser):
        parser.add_argument(
            "--check",
            metavar="OLD",
            help="compare with the index in this file or at this https URL, and write nothing",
        )

    def handle(self, *args, check=None, **options):
        if check:
            return self.compare(check)
        try:
            written = index.write()
        except index.InvalidIndex as error:
            raise CommandError(f"the index is invalid, nothing written: {error}") from None
        if written is None:
            self.stdout.write(f"no listing yet, {index.path()} left as it is")
        else:
            self.stdout.write(f"wrote {written}")

    def compare(self, source):
        try:
            if source.startswith("https://"):
                raw = fetch.download(source)
            else:
                raw = Path(source).read_bytes()
            old = json.loads(raw)
        except (OSError, ValueError, fetch.FetchError) as error:
            raise CommandError(f"no old index from {source}: {error}") from None
        if not isinstance(old, dict):
            raise CommandError(f"{source} holds no catalogue object")
        try:
            new = index.check(index.build())
        except index.InvalidIndex as error:
            raise CommandError(f"the database gives an invalid index: {error}") from None
        result = index.compare(old, new)
        if result.dropped:
            self.stdout.write(f"left out on purpose: {', '.join(result.dropped)}")
        for title, lines in (
            ("other differences", result.other),
            ("differences in id, version, download, sha256, size or tier", result.serious),
        ):
            if lines:
                self.stdout.write(f"{title}:")
                for line in lines:
                    self.stdout.write(f"  {line}")
        versions = sum(len(p["versions"]) for p in new["plugins"])
        summary = f"{len(new['plugins'])} listings and {versions} versions compared with {source}"
        if result.serious:
            raise CommandError(f"{summary}: {len(result.serious)} differences that must not be")
        self.stdout.write(f"{summary}: no difference in id, version, download, sha256, size or tier")
