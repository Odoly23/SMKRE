"""Backup no restore database husi pájina web (Sekretariadu / Superadmin).

Formatu rua:
  JSON (.json.gz) — `dumpdata`: la depende ba programa li'ur, funsiona iha PostgreSQL / MySQL / SQLite.
  SQL  (.sql.gz)  — pg_dump (PostgreSQL) / mysqldump (MySQL) / iterdump (SQLite); restore ho psql / mysql.
                    Presiza programa iha servidor (haree sql_disponivel()).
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
import os
import re
import shutil
import subprocess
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
RE_NARAN = re.compile(r'^sibar-(\d{8}-\d{6})-([a-z-]+)\.(json|sql)\.gz$')
FORMATU = ['json', 'sql']
MAX_UPLOAD_MB = 500


def pasta():
	p = Path(getattr(settings, 'BACKUP_DIR', '') or (settings.BASE_DIR / 'backup'))
	p.mkdir(parents=True, exist_ok=True)
	return p


def _naran(tipu, formatu='json'):
	return f'sibar-{timezone.localtime():%Y%m%d-%H%M%S}-{tipu}.{formatu}.gz'


# file backup válidu (naran tuir formatu; la aseita path ho "/" ka "..")
def file_backup(naran):
	if not RE_NARAN.match(naran or ''):
		return None
	f = pasta() / naran
	return f if f.is_file() else None


def lista():
	rez = []
	for f in pasta().glob('sibar-*.gz'):
		m = RE_NARAN.match(f.name)
		if not m:
			continue
		rez.append({'naran': f.name, 'tipu': m[2], 'formatu': m[3], 'tamañu': f.stat().st_size,
			'data': timezone.make_aware(datetime.strptime(m[1], '%Y%m%d-%H%M%S'))})
	return sorted(rez, key=lambda x: x['data'], reverse=True)


# hamoos backup tuan liu limite kada tipu
def roda():
	for tipu, n in BACKUP_RAI.items():
		for fmt in FORMATU:
			for b in [x for x in lista() if x['tipu'] == tipu and x['formatu'] == fmt][n:]:
				(pasta() / b['naran']).unlink(missing_ok=True)


def kria(tipu='manual', user=None, formatu='json'):
	assert tipu in TIPU and formatu in FORMATU
	f = pasta() / _naran(tipu, formatu)
	if formatu == 'sql':
		_sql_dump(f)
	else:
		call_command('dumpdata', natural_foreign=True, natural_primary=True, exclude=EXCLUI, indent=None, use_base_manager=True,   # inklui Lixeira
			
			output=str(f), verbosity=0)
	logger.warning('BACKUP %s %s: %s (%s KB) husi %s', tipu, formatu, f.name, f.stat().st_size // 1024, getattr(user, 'username', 'sistema'))
	roda()
	return f.name


# ── SQL (programa database) ──
def _db():
	return settings.DATABASES['default']


def _motor():
	e = _db()['ENGINE']
	return 'postgresql' if 'postgresql' in e else 'mysql' if 'mysql' in e else 'sqlite' if 'sqlite' in e else e


def _exe(naran, konfig):
	return getattr(settings, konfig, '') or shutil.which(naran)


def _env():
	env = dict(os.environ)
	pw = _db().get('PASSWORD') or ''
	env['PGPASSWORD'] = pw
	env['MYSQL_PWD'] = pw
	return env


def _pg_args():
	d = _db()
	a = []
	if d.get('HOST'):
		a += ['-h', str(d['HOST'])]
	if d.get('PORT'):
		a += ['-p', str(d['PORT'])]
	if d.get('USER'):
		a += ['-U', str(d['USER'])]
	return a


def _my_args():
	d = _db()
	a = []
	if d.get('HOST'):
		a += ['-h', str(d['HOST'])]
	if d.get('PORT'):
		a += ['-P', str(d['PORT'])]
	if d.get('USER'):
		a += ['-u', str(d['USER'])]
	return a


# SQL bele uza? (ok, testu esplikasaun)
def sql_disponivel():
	m = _motor()
	if m == 'sqlite':
		return True, 'SQLite'
	if m == 'postgresql':
		d, r = _exe('pg_dump', 'PG_DUMP'), _exe('psql', 'PSQL')
		if not d:
			return False, _('Programa pg_dump la iha iha servidor (husu hosting ka hatama PG_DUMP iha .env).')
		return True, 'pg_dump' + ('' if r else ' (' + _('restore presiza psql') + ')')
	if m == 'mysql':
		return (True, 'mysqldump') if _exe('mysqldump', 'MYSQLDUMP') else (False, _('Programa mysqldump la iha iha servidor.'))
	return False, m


def _hala(cmd, stdin=None, stdout=None):
	r = subprocess.run(cmd, stdin=stdin, stdout=stdout or subprocess.PIPE, stderr=subprocess.PIPE, env=_env(), timeout=1800)
	if r.returncode != 0:
		erru = (r.stderr or b'').decode('utf-8', 'replace').strip().splitlines()
		raise ValueError((erru[-1] if erru else f'{cmd[0]} falla')[:300])
	return r


def _sql_dump(f):
	m = _motor()
	ok, info = sql_disponivel()
	if not ok:
		raise ValueError(info)
	tmp = f.with_suffix('.tmp')
	try:
		if m == 'sqlite':
			from django.db import connection
			connection.ensure_connection()
			with gzip.open(tmp, 'wt', encoding='utf-8') as out:
				for linha in connection.connection.iterdump():
					out.write(linha + '\n')
		else:
			if m == 'postgresql':
				cmd = [_exe('pg_dump', 'PG_DUMP'), '--clean', '--if-exists', '--no-owner', '--no-privileges', *_pg_args(), str(_db()['NAME'])]
			else:
				cmd = [_exe('mysqldump', 'MYSQLDUMP'), '--single-transaction', '--routines', *_my_args(), str(_db()['NAME'])]
			r = _hala(cmd)
			with gzip.open(tmp, 'wb') as out:
				out.write(r.stdout)
		os.replace(tmp, f)
	finally:
		if tmp.exists():
			tmp.unlink()


# file .sql.gz → .sql temporáriu (programa presiza testu, la'ós gzip) → stdin
def _hala_sql(cmd, f):
	tmp = f.with_name(f.name + '.restore.tmp')
	try:
		with gzip.open(f, 'rb') as g, open(tmp, 'wb') as out:
			shutil.copyfileobj(g, out, 1024 * 1024)
		with open(tmp, 'rb') as inp:
			_hala(cmd, stdin=inp, stdout=subprocess.DEVNULL)
	finally:
		tmp.unlink(missing_ok=True)


def _sql_restore(f):
	from django.db import connection
	m = _motor()
	if connection.in_atomic_block:
		raise ValueError('restore SQL labele iha transaction')
	connection.close()                                   # koneksaun Django la kaer lock (DROP TABLE la hein)
	if m == 'postgresql':
		exe = _exe('psql', 'PSQL')
		if not exe:
			raise ValueError(_('Programa psql la iha iha servidor — uza backup JSON ba restore.'))
		_hala_sql([exe, '-v', 'ON_ERROR_STOP=1', '--single-transaction', '-q', *_pg_args(), '-d', str(_db()['NAME'])], f)
	elif m == 'mysql':
		exe = _exe('mysql', 'MYSQL')
		if not exe:
			raise ValueError(_('Programa mysql la iha iha servidor — uza backup JSON ba restore.'))
		_hala_sql([exe, *_my_args(), str(_db()['NAME'])], f)
	elif m == 'sqlite':
		raise ValueError(_('Restore SQL la suporta ba SQLite — uza backup JSON.'))
	else:
		raise ValueError(m)
	# sesaun husi backup la bele moris fali (seguransa): ema hotu login fali
	from django.contrib.sessions.models import Session
	Session.objects.all().delete()
	try:
		from users.models import SesaunAtivu
		SesaunAtivu.objects.all().delete()
	except Exception:
		pass


# backup automátiku (cron kada loron): loron + fulan (loron 1) + tinan (1 Janeiru); JSON sempre, SQL se iha programa
def automatiku():
	hoje = timezone.localdate()
	tipus = ['loron'] + (['fulan'] if hoje.day == 1 else []) + (['tinan'] if hoje.day == 1 and hoje.month == 1 else [])
	sql_ok = sql_disponivel()[0]
	feitu = []
	for t in tipus:
		feitu.append(kria(t))
		if sql_ok:
			try:
				feitu.append(kria(t, formatu='sql'))
			except ValueError as e:                     # SQL falla la para JSON
				logger.warning('BACKUP SQL %s falla: %s', t, e)
	return feitu


# valida file upload: gzip + JSON lista objetu Django (model/fields)
def valida_upload(f):
	if f.size > MAX_UPLOAD_MB * 1024 * 1024:
		raise ValueError(_('File boot liu (máximu %(n)s MB).') % {'n': MAX_UPLOAD_MB})
	naran = (getattr(f, 'name', '') or '').lower()
	if naran.endswith('.sql.gz'):
		return _upload_sql(f)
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


def _upload_sql(f):
	try:
		with gzip.open(f, 'rt', encoding='utf-8', errors='replace') as g:
			kabesa = g.read(20000)
	except (OSError, EOFError):
		raise ValueError(_("File la'ós backup SIBAR (.sql.gz) válidu."))
	m = _motor()
	marka = {'postgresql': 'PostgreSQL database dump', 'mysql': 'MySQL dump', 'sqlite': 'CREATE TABLE'}.get(m, '')
	if not marka or marka not in kabesa or not ('kazu_kazu' in kabesa or _iha_kazu(f)):
		raise ValueError(_("File SQL la'ós backup SIBAR ba database ne'e (%(m)s).") % {'m': m})
	f.seek(0)
	dest = pasta() / _naran('upload', 'sql')
	with open(dest, 'wb') as out:
		for chunk in f.chunks():
			out.write(chunk)
	roda()
	return dest.name


def _iha_kazu(f):
	f.seek(0)
	with gzip.open(f, 'rt', encoding='utf-8', errors='replace') as g:
		return any('kazu_kazu' in linha for linha in g)


# RESTORE: backup seguransa → hamoos dadus hotu → hatama dadus backup (transaksaun ida: falla = la muda buat ida)
def restore(naran, user=None):
	f = file_backup(naran)
	if not f:
		raise ValueError(_('File backup la hetan.'))
	seguransa = kria('molok-restore', user)
	if f.name.endswith('.sql.gz'):
		_sql_restore(f)
	else:
		with transaction.atomic():
			call_command('flush', interactive=False, verbosity=0)
			call_command('loaddata', str(f), verbosity=0)
	logger.warning('RESTORE husi %s husi %s (backup seguransa: %s)', f.name, getattr(user, 'username', '?'), seguransa)
	return seguransa
