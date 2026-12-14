"""Write index.json from the database into REGISTRY_PUBLIC_DIR (submissions.index). Every
decision writes it too. The container runs it at each start, after the migrations, so a new
volume or a restored database gets its index back at once. While the database holds no listing
it writes nothing and leaves the file that is there."""

from django.core.management.base import BaseCommand, CommandError

from submissions import index


class Command(BaseCommand):
    help = "Write the registry's index.json from the database."

    def handle(self, *args, **options):
        try:
            written = index.write()
        except index.InvalidIndex as error:
            raise CommandError(f"the index is invalid, nothing written: {error}") from None
        if written is None:
            self.stdout.write(f"no listing yet, {index.path()} left as it is")
        else:
            self.stdout.write(f"wrote {written}")
