from django.core.management.base import BaseCommand

from landing_page.models import MeetingDeletion


class Command(BaseCommand):
    help = 'Delete expired calendar undo and redo history.'

    def handle(self, *args, **options):
        MeetingDeletion.purge_expired()
