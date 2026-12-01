"""Backup no restore database husi pájina web (Sekretariadu / Superadmin).

Formatu: JSON kompresadu (.json.gz) husi `dumpdata` — la depende ba pg_dump, funsiona iha PostgreSQL / MySQL / SQLite.
Fatin: BACKUP_DIR (default <projetu>/backup, LA'ÓS públiku). Foto / dokumentu (media/) la tama — backup ketak.

Tipu no tempu rai:
  loron  — automátiku kada loron (cron knaar_loron)        → rai BACKUP_RAI['loron'] ikus
  fulan  — automátiku loron 1 kada fulan                   → rai BACKUP_RAI['fulan'] ikus
  tinan  — automátiku 1 Janeiru                            → rai BACKUP_RAI['tinan'] ikus
  manual — butaun "Backup agora"                           → rai BACKUP_RAI['manual'] ikus
  molok-restore — automátiku molok restore (seguransa)     → rai BACKUP_RAI['molok-restore'] ikus
  upload — file ne'ebé utilizador upload atu restore
"""
import gzip
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from django.conf import settings
from django.core.management import call_command
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

logger = logging.getLogger('smkre.seguransa')

TIPU = ['loron', 'fulan', 'tinan', 'manual', 'molok-restore', 'upload']
BACKUP_RAI = {'loron': 14, 'fulan': 12, 'tinan': 10, 'manual': 20, 'molok-restore': 5, 'upload': 5}
# la tama iha backup: dadus tékniku ne'ebé Django kria fali, sesaun, log tentativa login
EXCLUI = ['contenttypes', 'auth.permission', 'sessions', 'admin.logentry', 'axes', 'users.sesaunativu']
RE_NARAN = re.compile(r'^sibar-(\d{8}-\d{6})-([a-z-]+)\.json\.gz$')
MAX_UPLOAD_MB = 500


def pasta():
	p = Path(getattr(settings, 'BACKUP_DIR', '') or (settings.BASE_DIR / 'backup'))
	p.mkdir(parents=True, exist_ok=True)
	return p


def _naran(tipu):
	return f'sibar-{timezone.localtime():%Y%m%d-%H%M%S}-{tipu}.json.gz'


# file backup válidu (naran tuir formatu; la aseita path ho "/" ka "..")
def file_backup(naran):
	if not RE_NARAN.match(naran or ''):
		return None
	f = pasta() / naran
	return f if f.is_file() else None


def lista():
	rez = []
	for f in pasta().glob('sibar-*.json.gz'):
		m = RE_NARAN.match(f.name)
		if not m:
			continue
		rez.append({'naran': f.name, 'tipu': m[2], 'tamañu': f.stat().st_size,
			'data': timezone.make_aware(datetime.strptime(m[1], '%Y%m%d-%H%M%S'))})
	return sorted(rez, key=lambda x: x['data'], reverse=True)


# hamoos backup tuan liu limite kada tipu
def roda():
	for tipu, n in BACKUP_RAI.items():
		for b in [x for x in lista() if x['tipu'] == tipu][n:]:
			(pasta() / b['naran']).unlink(missing_ok=True)


def kria(tipu='manual', user=None):
	assert tipu in TIPU
	f = pasta() / _naran(tipu)
	call_command('dumpdata', natural_foreign=True, natural_primary=True, exclude=EXCLUI, indent=None,
		output=str(f), verbosity=0)
	logger.warning('BACKUP %s: %s (%s KB) husi %s', tipu, f.name, f.stat().st_size // 1024, getattr(user, 'username', 'sistema'))
	roda()
	return f.name


# backup automátiku (cron kada loron): loron + fulan (loron 1) + tinan (1 Janeiru)
def automatiku():
	hoje = timezone.localdate()
	feitu = [kria('loron')]
	if hoje.day == 1:
		feitu.append(kria('fulan'))
		if hoje.month == 1:
			feitu.append(kria('tinan'))
	return feitu


# valida file upload: gzip + JSON lista objetu Django (model/fields)
def valida_upload(f):
	if f.size > MAX_UPLOAD_MB * 1024 * 1024:
		raise ValueError(_('File boot liu (máximu %(n)s MB).') % {'n': MAX_UPLOAD_MB})
	try:
		with gzip.open(f, 'rt', encoding='utf-8') as g:
			dadus = json.load(g)
	except (OSError, ValueError, EOFError):
		raise ValueError(_("File la'ós backup SIBAR (.json.gz) válidu."))
	if not isinstance(dadus, list) or not dadus or not all(isinstance(o, dict) and 'model' in o and 'fields' in o for o in dadus[:50]):
		raise ValueError(_("File la'ós backup SIBAR válidu."))
	if not any(o['model'] == 'kazu.kazu' or o['model'] == 'auth.user' for o in dadus):
		raise ValueError(_('File backup la iha dadus SIBAR (utilizador / kazu).'))
	f.seek(0)
	dest = pasta() / _naran('upload')
	with open(dest, 'wb') as out:
		for chunk in f.chunks():
			out.write(chunk)
	roda()
	return dest.name


# RESTORE: backup seguransa → hamoos dadus hotu → hatama dadus backup (transaksaun ida: falla = la muda buat ida)
def restore(naran, user=None):
	f = file_backup(naran)
	if not f:
		raise ValueError(_('File backup la hetan.'))
	seguransa = kria('molok-restore', user)
	with transaction.atomic():
		call_command('flush', interactive=False, verbosity=0)
		call_command('loaddata', str(f), verbosity=0)
	logger.warning('RESTORE husi %s husi %s (backup seguransa: %s)', f.name, getattr(user, 'username', '?'), seguransa)
	return seguransa
