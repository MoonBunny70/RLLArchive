from django.core.management.base import BaseCommand

from pages.undo import cleanup_expired


class Command(BaseCommand):
    help = "Удалить истёкшие сеансы редактора и неиспользуемые резервные файлы."

    def handle(self, *args, **options):
        total = 0
        while count := cleanup_expired():
            total += count
        self.stdout.write(f"Удалено сеансов редактора — {total}")
