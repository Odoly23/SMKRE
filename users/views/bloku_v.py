"""Konta bloku (django-axes): login sala AXES_FAILURE_LIMIT dala → bloku AXES_COOLOFF_TIME.
Superadmin / Sekretariadu (config.rbac.ROLE_LOKE_LOGIN) bele loke molok tempu remata."""
import logging
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from config.decorators import allowed_users
from config.rbac import ROLE_LOKE_LOGIN

logger = logging.getLogger('smkre.seguransa')


def _tentativa():
	from axes.models import AccessAttempt
	limite = settings.AXES_FAILURE_LIMIT
	desde = timezone.now() - settings.AXES_COOLOFF_TIME
	rez = {}
	for a in AccessAttempt.objects.filter(attempt_time__gte=desde).order_by('-attempt_time'):
		r = rez.setdefault(a.username or '', {'username': a.username or '', 'ips': set(), 'falla': 0, 'ikus': a.attempt_time})
		r['ips'].add(a.ip_address or '?')
		r['falla'] = max(r['falla'], a.failures_since_start)
	naran = {u.username: u for u in User.objects.filter(username__in=rez.keys()).select_related('pesoaluser__pesoal')}
	for r in rez.values():
		u = naran.get(r['username'])
		r['naran'] = getattr(getattr(getattr(u, 'pesoaluser', None), 'pesoal', None), 'name', '') if u else ''
		r['iha_konta'] = u is not None
		r['bloku'] = r['falla'] >= limite
		r['loke_iha'] = r['ikus'] + settings.AXES_COOLOFF_TIME
		r['ips'] = ', '.join(sorted(r['ips']))
	lista = sorted(rez.values(), key=lambda r: (not r['bloku'], -r['falla']))
	return lista, limite


@login_required
@allowed_users(allowed_roles=ROLE_LOKE_LOGIN)
def KontaBloku(request):
	lista, limite = _tentativa()
	return render(request, 'users/bloku.html', {
		'page': 'konta-bloku', 'title': _('Konta Bloku'), 'legend': _('Konta Bloku'),
		'bloku': [r for r in lista if r['bloku']], 'sala': [r for r in lista if not r['bloku']],
		'limite': limite, 'minutu': int(settings.AXES_COOLOFF_TIME.total_seconds() // 60),
	})


@login_required
@allowed_users(allowed_roles=ROLE_LOKE_LOGIN)
@require_POST
def KontaLoke(request):
	from axes.utils import reset
	username = (request.POST.get('username') or '').strip()[:150]
	if username:
		n = reset(username=username)
		logger.warning('LOKE KONTA BLOKU %s husi %s (tentativa %s)', username, request.user.username, n)
		messages.success(request, _('Konta %(u)s loke ona. Nia bele koko login fali agora.') % {'u': username})
	return redirect('user-bloku')
