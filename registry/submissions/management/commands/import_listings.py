"""Import the listings of taflor/registry once, at the cutover (README.md, "Cutover"):

    manage.py import_listings DIR [--commit SHA] [--no-fetch]

DIR holds ``plugins/*.toml``, for example ``git archive --prefix=registry/ <commit> plugins``
unpacked into /tmp. ``--commit`` names the taflor/registry commit in the audit rows. A second
run changes nothing (submissions.importing). It doesn't write the index: run write_index
afterwards."""

from django.core.management.base import BaseCommand, CommandError

from submissions import importing


class Command(BaseCommand):
    help = "Import taflor/registry's plugins/*.toml as listings and versions."

    def add_arguments(self, parser):
        parser.add_argument("folder", metavar="DIR", help="the folder that holds plugins/")
        parser.add_argument("--commit", default="", help="the taflor/registry commit, for the audit")
        parser.add_argument(
            "--no-fetch",
            dest="fetch",
            action="store_false",
            help="don't fetch the newest archives for the listing texts",
        )

    def handle(self, *args, folder, commit, fetch, **options):
        try:
            outcome = importing.import_listings(folder, commit=commit, fetch=fetch)
        except importing.ImportProblem as error:
            raise CommandError(f"nothing imported: {error}") from None
        for note in outcome.notes:
            self.stdout.write(f"note: {note}")
        for submission in outcome.waiting:
            self.stdout.write(
                f"waiting: submission {submission.pk} ({submission.plugin_id} {submission.version}) is listed "
                "now, reject it in the review"
            )
        self.stdout.write(
            f"imported {len(outcome.listings)} listings and {len(outcome.versions)} versions, "
            f"{outcome.skipped} versions were there already. Run write_index next."
        )
