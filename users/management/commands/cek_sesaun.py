"""Diagnóstiku "login ida de'it": middleware ativu? tabela iha? sesaun ativu agora.
Uza: python manage.py cek_sesaun [email]"""
from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
	help = "Haree konfigurasaun no sesaun ativu (login ida de'it kada utilizador)."

	def add_arguments(self, parser):
		parser.add_argument('email', nargs='?')

	def handle(self, *args, **o):
		from users.models import SesaunAtivu
		from users.sesaun import idle
		mw = 'smkre.middleware.SesaunUnikuMiddleware' in settings.MIDDLEWARE
		self.stdout.write(f'[1] Middleware SesaunUniku: {"OK" if mw else "LA IHA (git pull + restart?)"}')
		self.stdout.write(f'[2] Session engine: {settings.SESSION_ENGINE}')
		self.stdout.write(f'[3] Minutu la ativu (SESAUN_IDLE_MINUTU): {int(idle().total_seconds() // 60)}')
		try:
			qs = SesaunAtivu.objects.select_related('user').order_by('-last_seen')
			if o.get('email'):
				qs = qs.filter(user__username=o['email'].lower())
			n = qs.count()
		except Exception as e:                       # tabela la iha → migrate
			self.stdout.write(self.style.ERROR(f'[4] Tabela sesaun: ERRU ({e}). Halo: python manage.py migrate'))
			return
		self.stdout.write(f'[4] Sesaun rejistu: {n}')
		agora = timezone.now()
		for r in qs[:30]:
			moris = Session.objects.filter(session_key=r.session_key, expire_date__gt=agora).exists()
			ativu = moris and r.last_seen >= agora - idle()
			self.stdout.write(f'    {r.user.username:<32} {r.dispozitivu:<18} IP {r.ip or "-":<15} '
				f'ikus {timezone.localtime(r.last_seen):%d/%m %H:%M}  {"ATIVU (bloka dispozitivu seluk)" if ativu else "la ativu"}')
