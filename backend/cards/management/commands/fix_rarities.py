"""Recalculates card rarities across the catalog using resolve_rarity()."""
from collections import Counter

from django.core.management.base import BaseCommand

from cards.importer import invalidate_facets
from cards.models import Card
from cards.parsing import resolve_rarity


class Command(BaseCommand):
    help = "Fix swapped or missing card rarities across the catalog based on official image filenames."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Report changes without saving to the database.")

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        changed = []
        transitions = Counter()

        for card in Card.objects.only("id", "card_number", "rarity", "rarity_code", "image_url").iterator(chunk_size=1000):
            new_rarity, new_code = resolve_rarity(card.rarity, card.rarity_code, card.image_url, card.card_number)
            if (new_rarity, new_code) != (card.rarity, card.rarity_code):
                transitions[(card.rarity_code or "(empty)", new_code)] += 1
                card.rarity = new_rarity
                card.rarity_code = new_code
                changed.append(card)

        if not changed:
            self.stdout.write("All card rarities are already consistent.")
            return

        for (old, new), count in transitions.most_common():
            self.stdout.write(f"  {old} -> {new}: {count}")

        if dry_run:
            self.stdout.write(self.style.WARNING(f"Dry run: {len(changed)} cards would be updated."))
            return

        Card.objects.bulk_update(changed, ["rarity", "rarity_code"], batch_size=500)
        invalidate_facets()
        self.stdout.write(self.style.SUCCESS(f"Updated {len(changed)} cards."))
