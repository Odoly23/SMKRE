"""Hamoos dadus (Superadmin de'it): butaun "Hamoos" → Lixeira (soft delete).
Pájina Lixeira: restore ka hamoos permanente. POST + konfirmasaun iha pájina (js-confirm)."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST
from config.decorators import allowed_users
from config.rbac import ROLE_HAMOOS
from main import hamoos as H

# tipu → (kampu iha URL, url detalla (erru), url lista (susesu))
URL = {
	'utilizador': ('uuid', 'pesoal-detail', 'pesoal-list'),
	'kazu': ('pk', 'kazu-detail', 'kazu-list'),
	'survei': ('pk', 'legal-survei-detail', 'legal-survei-list'),
	'dokumentu': ('pk', 'legal-dok-detail', 'legal-vault'),
	'publikasaun': ('pk', 'publikasaun-update', 'publikasaun-list'),
}


def _obj(tipu, pk, lixeira):
	if tipu not in URL:
		raise Http404
	Modelu = H.tipus()[tipu][0]
	obj = Modelu.todos.filter(**{URL[tipu][0]: pk}, hamoos_iha__isnull=not lixeira).first()
	if obj is None:
		raise Http404
	return obj


# Butaun "Hamoos" iha pájina detalla / lista → Lixeira
@login_required
@allowed_users(allowed_roles=ROLE_HAMOOS)
@require_POST
def hamoos(request, tipu, pk):
	obj = _obj(tipu, pk, lixeira=False)
	kampu, url_detalla, url_lista = URL[tipu]
	try:
		naran = H.ba_lixeira(tipu, obj, request.user)
	except ValidationError as e:
		messages.error(request, ' '.join(e.messages))
		return redirect(url_detalla, **({'uuid': pk} if url_detalla in ('pesoal-detail', 'kazu-detail') else {'pk': pk}))
	messages.success(request, _('Muda ba Lixeira: %(n)s. La mosu ona ba utilizador seluk; Superadmin bele restore iha Lixeira.') % {'n': naran})
	return redirect(url_lista)


@login_required
@allowed_users(allowed_roles=ROLE_HAMOOS)
def lixeira(request):
	dadus = H.lista_lixeira()
	f = request.GET.get('tipu', '')
	context = {
		'page': 'lixeira', 'title': _('Lixeira'), 'legend': _('Lixeira'), 'f_tipu': f,
		'grupu': [(t, label, objs) for t, (label, objs) in dadus.items() if not f or f == t],
		'tipu_list': [(t, label, len(objs)) for t, (label, objs) in dadus.items()],
		'total': sum(len(objs) for label, objs in dadus.values()),
	}
	return render(request, 'main/lixeira.html', context)


@login_required
@allowed_users(allowed_roles=ROLE_HAMOOS)
@require_POST
def lixeiraRestore(request, tipu, pk):
	naran = H.restore(tipu, _obj(tipu, pk, lixeira=True), request.user)
	messages.success(request, _('Restore ona: %(n)s. Dadus mosu fali ba utilizador sira.') % {'n': naran})
	return redirect('lixeira')


@login_required
@allowed_users(allowed_roles=ROLE_HAMOOS)
@require_POST
def lixeiraPermanente(request, tipu, pk):
	obj = _obj(tipu, pk, lixeira=True)
	try:
		naran = H.permanente(tipu, obj, request.user)
	except ValidationError as e:
		messages.error(request, ' '.join(e.messages))
		return redirect('lixeira')
	messages.success(request, _('Hamoos permanente: %(n)s') % {'n': naran})
	return redirect('lixeira')
