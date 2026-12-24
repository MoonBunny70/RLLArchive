from django.core.management.base import BaseCommand
from pages.workflow import purge


class Command(BaseCommand):
    help = "Удаляет отклонённые и отозванные запросы старше 30 дней и временные файлы."

    def handle(self, *args, **options):
        self.stdout.write(f"Удалено запросов — {purge()}")
