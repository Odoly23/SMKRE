"""Pájina Backup Database (Administrasaun): Sekretariadu / Superadmin (config.rbac.ROLE_BACKUP)."""
import logging
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from config.decorators import allowed_users
from config.rbac import ROLE_BACKUP
from main import backup as B

logger = logging.getLogger('smkre.seguransa')
LABEL = lambda: {'loron': _('Loron'), 'fulan': _('Fulan'), 'tinan': _('Tinan'), 'manual': _('Manual'),
	'molok-restore': _('Molok restore'), 'upload': _('Upload')}


@login_required
@allowed_users(allowed_roles=ROLE_BACKUP)
def backupLista(request):
	f_tipu = request.GET.get('tipu', '')
	lista = B.lista()
	label = LABEL()
	for b in lista:
		b['label'] = label.get(b['tipu'], b['tipu'])
	if f_tipu in label:
		lista = [b for b in lista if b['tipu'] == f_tipu]
	f_fmt = request.GET.get('formatu', '')
	if f_fmt in B.FORMATU:
		lista = [b for b in lista if b['formatu'] == f_fmt]
	sql_ok, sql_info = B.sql_disponivel()
	context = {
		'page': 'backup', 'objects': lista, 'f_tipu': f_tipu, 'f_fmt': f_fmt, 'tipu_list': list(label.items()),
		'sql_ok': sql_ok, 'sql_info': sql_info,
		'rai': B.BACKUP_RAI, 'max_mb': B.MAX_UPLOAD_MB,
		'title': _('Backup Database'), 'legend': _('Backup Database'),
	}
	return render(request, 'main/backup.html', context)


@login_required
@allowed_users(allowed_roles=ROLE_BACKUP)
@require_POST
def backupKria(request):
	try:
		formatu = request.POST.get('formatu', 'json')
		naran = B.kria('manual', request.user, formatu if formatu in B.FORMATU else 'json')
		messages.success(request, _('Backup kria ona: %(n)s') % {'n': naran})
	except Exception as e:
		logger.exception('Backup falla')
		messages.error(request, _('Backup falla: %(e)s') % {'e': e})
	return redirect('backup-lista')


@login_required
@allowed_users(allowed_roles=ROLE_BACKUP)
def backupDownload(request, naran):
	f = B.file_backup(naran)
	if not f:
		raise Http404
	logger.warning('BACKUP download %s husi %s', naran, request.user.username)
	return FileResponse(open(f, 'rb'), as_attachment=True, filename=naran, content_type='application/gzip')


@login_required
@allowed_users(allowed_roles=ROLE_BACKUP)
@require_POST
def backupUpload(request):
	f = request.FILES.get('file')
	if not f:
		messages.error(request, _('Hili file backup (.json.gz / .sql.gz).'))
		return redirect('backup-lista')
	try:
		naran = B.valida_upload(f)
		messages.success(request, _('File backup upload ona: %(n)s. Klik "Restore" iha liña ne\'e atu hatama.') % {'n': naran})
	except ValueError as e:
		messages.error(request, str(e))
	return redirect('backup-lista')


@login_required
@allowed_users(allowed_roles=ROLE_BACKUP)
@require_POST
def backupHamoos(request, naran):
	f = B.file_backup(naran)
	if f:
		f.unlink()
		logger.warning('BACKUP hamoos %s husi %s', naran, request.user.username)
		messages.success(request, _('Backup hamoos ona: %(n)s') % {'n': naran})
	return redirect('backup-lista')


# RESTORE: tenke hakerek "RESTORE" + password utilizador. Hafoin restore: sesaun hotu remata → login fali.
@login_required
@allowed_users(allowed_roles=ROLE_BACKUP)
@require_POST
def backupRestore(request, naran):
	if request.POST.get('konfirma', '').strip().upper() != 'RESTORE' or not request.user.check_password(request.POST.get('password', '')):
		messages.error(request, _('Restore kansela: hakerek RESTORE no ita-nia password ho loos.'))
		return redirect('backup-lista')
	user = request.user.username
	try:
		seguransa = B.restore(naran, request.user)
	except Exception as e:
		logger.exception('Restore falla')
		messages.error(request, _('Restore falla (dadus la muda): %(e)s') % {'e': e})
		return redirect('backup-lista')
	return render(request, 'main/backup_restore_ok.html', {'naran': naran, 'seguransa': seguransa, 'user_restore': user, 'sem_tab_check': True})
