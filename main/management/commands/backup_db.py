"""Backup database manual husi terminal: python manage.py backup_db [--tipu manual|loron|fulan|tinan]"""
from django.core.management.base import BaseCommand
from main.backup import kria, pasta


class Command(BaseCommand):
	help = "Kria backup database (JSON .gz) iha BACKUP_DIR."

	def add_arguments(self, parser):
		parser.add_argument('--tipu', default='manual', choices=['manual', 'loron', 'fulan', 'tinan'])

	def handle(self, *args, **o):
		naran = kria(o['tipu'])
		self.stdout.write(self.style.SUCCESS(f'Backup: {pasta() / naran}'))
