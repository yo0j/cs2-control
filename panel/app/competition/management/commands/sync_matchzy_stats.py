from django.core.management.base import BaseCommand

from competition.sync import sync_matchzy


class Command(BaseCommand):
    help = "Import finished MatchZy matches from matchzy.db (baseline on first run, then new matches only)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--soft",
            action="store_true",
            help="Respect the minimum sync interval instead of forcing a snapshot.",
        )

    def handle(self, *args, **options):
        result = sync_matchzy(force=not options["soft"], raise_errors=False)
        if result.get("skipped"):
            self.stdout.write("MatchZy sync skipped (recent sync).")
            return
        if result.get("error"):
            self.stderr.write(f"MatchZy sync error: {result['error']}")
            return
        if result.get("baseline_created"):
            self.stdout.write(
                f"MatchZy baseline initialized: {result.get('baseline_count', 0)} existing matches ignored."
            )
            return
        self.stdout.write(
            f"MatchZy sync done: imported={result.get('imported', 0)} updated={result.get('updated', 0)}"
        )
