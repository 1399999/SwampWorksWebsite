from django.core.management.base import BaseCommand

from landing_page.models import DocumentChange


class Command(BaseCommand):
    help = 'Delete expired document undo and redo history.'

    def handle(self, *args, **options):
        DocumentChange.purge_expired()
