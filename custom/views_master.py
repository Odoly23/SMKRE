"""Dadus Master (Superadmin de'it, config.rbac.ROLE_MASTER): aumenta / edita / hamoos dadus suporta
ne'ebé formuláriu sira uza — wilayah (munisípiu → aldeia), pozisaun, tipu kazu, tipu rai, tipu eviksaun, tipu ator…
Hamoos: de'it bainhira dadus seidauk uza; se uza ona → sujere "La ativu" (subar husi formuláriu, dadus tuan la lakon)."""
import logging
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import ProtectedError, Q
from django.forms import modelform_factory
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _, gettext_lazy as _l
from django.views.decorators.http import require_POST
from config.decorators import allowed_users
from config.rbac import ROLE_MASTER
from custom.models import Munisipiu, PostuAdministrativu, Suku, Aldeia, Pozisaun, \
	TipuKonflitu, TipuRai, TipuEviksaun, TipuAtor, EstraguPatrimoniu, NesesidadeUrjente

logger = logging.getLogger('smkre.seguransa')
BAZE = ['code', 'name', 'order', 'is_active']

# tipu (URL) → (modelu, label, kampu formuláriu, kampu "parente" ba lista, ikon, grupu)
MASTER = {
	'munisipiu': (Munisipiu, _l('Munisípiu'), ['code', 'name', 'latitude', 'longitude', 'order', 'is_active'], None, 'fa-map', _l('Wilayah')),
	'postu': (PostuAdministrativu, _l('Postu Administrativu'), ['munisipiu'] + BAZE, 'munisipiu', 'fa-map-signs', _l('Wilayah')),
	'suku': (Suku, _l('Suku'), ['postu', 'code', 'name', 'latitude', 'longitude', 'order', 'is_active'], 'postu', 'fa-map-pin', _l('Wilayah')),
	'aldeia': (Aldeia, _l('Aldeia'), ['suku'] + BAZE, 'suku', 'fa-home', _l('Wilayah')),
	'tipu-kazu': (TipuKonflitu, _l('Tipu Kazu (konflitu)'), BAZE + ['presiza_esplika'], None, 'fa-tags', _l('Kazu')),
	'tipu-rai': (TipuRai, _l('Tipu Rai'), BAZE, None, 'fa-tree', _l('Kazu')),
	'tipu-eviksaun': (TipuEviksaun, _l('Tipu Eviksaun'), BAZE, None, 'fa-bullhorn', _l('Kazu')),
	'tipu-ator': (TipuAtor, _l('Tipu Ator'), BAZE, None, 'fa-users', _l('Kazu')),
	'estragu': (EstraguPatrimoniu, _l('Estragu Patrimóniu'), BAZE, None, 'fa-chain-broken', _l('Kazu')),
	'nesesidade': (NesesidadeUrjente, _l('Nesesidade Urjente'), BAZE, None, 'fa-medkit', _l('Kazu')),
	'pozisaun': (Pozisaun, _l('Pozisaun (kargu staf)'), BAZE, None, 'fa-id-badge', _l('Staf')),
}


def _cfg(tipu):
	if tipu not in MASTER:
		raise Http404
	return MASTER[tipu]


def _form(Modelu, kampu):
	F = modelform_factory(Modelu, fields=kampu)
	for nm in ('munisipiu', 'postu', 'suku'):
		if nm in kampu:
			F.base_fields[nm].queryset = F.base_fields[nm].queryset.model.objects.order_by('name')
	return F


@login_required
@allowed_users(allowed_roles=ROLE_MASTER)
def masterLista(request):
	grupu = {}
	for tipu, (Modelu, label, kampu, parente, ikon, g) in MASTER.items():
		grupu.setdefault(str(g), []).append({'tipu': tipu, 'label': label, 'ikon': ikon,
			'total': Modelu.objects.count(), 'ativu': Modelu.objects.filter(is_active=True).count()})
	return render(request, 'custom/master_index.html', {'page': 'master', 'grupu': grupu,
		'title': _('Dadus Master'), 'legend': _('Dadus Master')})


@login_required
@allowed_users(allowed_roles=ROLE_MASTER)
def masterTipu(request, tipu):
	Modelu, label, kampu, parente, ikon, g = _cfg(tipu)
	qs = Modelu.objects.all()
	if parente:
		qs = qs.select_related(parente)
	q = (request.GET.get('q') or '').strip()[:80]
	if q:
		f = Q(code__icontains=q) | Q(name__icontains=q)
		if parente:
			f |= Q(**{f'{parente}__name__icontains': q})
		qs = qs.filter(f)
	st = request.GET.get('status', '')
	if st in ('1', '0'):
		qs = qs.filter(is_active=st == '1')
	pajina = Paginator(qs.order_by(*( [f'{parente}__name'] if parente else []), 'order', 'name'), 25).get_page(request.GET.get('page'))
	return render(request, 'custom/master_lista.html', {'page': 'master', 'tipu': tipu, 'label': label, 'ikon': ikon,
		'parente': parente, 'parente_label': Modelu._meta.get_field(parente).verbose_name if parente else '',
		'objects': pajina, 'q': q, 'status': st, 'title': label, 'legend': label})


@login_required
@allowed_users(allowed_roles=ROLE_MASTER)
def masterForm(request, tipu, pk=None):
	Modelu, label, kampu, parente, ikon, g = _cfg(tipu)
	obj = get_object_or_404(Modelu, pk=pk) if pk else None
	F = _form(Modelu, kampu)
	form = F(request.POST or None, instance=obj)
	if request.method == 'POST' and form.is_valid():
		o = form.save()
		logger.warning('MASTER %s %s: %s husi %s', 'edita' if pk else 'aumenta', tipu, o, request.user.username)
		messages.success(request, (_('Dadus atualiza ona: %(n)s') if pk else _('Dadus foun rai ona: %(n)s')) % {'n': o})
		return redirect('master-tipu', tipu=tipu)
	return render(request, 'custom/master_form.html', {'page': 'master', 'tipu': tipu, 'label': label, 'form': form, 'obj': obj,
		'title': label, 'legend': (_('Edita') if obj else _('Aumenta')) + ' · ' + str(label)})


@login_required
@allowed_users(allowed_roles=ROLE_MASTER)
@require_POST
def masterHamoos(request, tipu, pk):
	Modelu, label, kampu, parente, ikon, g = _cfg(tipu)
	obj = get_object_or_404(Modelu, pk=pk)
	naran = str(obj)
	try:
		obj.delete()
	except ProtectedError:
		messages.error(request, _('"%(n)s" labele hamoos tanba uza hela iha dadus seluk (kazu, utilizador ka wilayah). Edita no hasai marka "Ativu" atu subar husi formuláriu.') % {'n': naran})
		return redirect('master-tipu', tipu=tipu)
	logger.warning('MASTER hamoos %s: %s husi %s', tipu, naran, request.user.username)
	messages.success(request, _('Hamoos ona: %(n)s') % {'n': naran})
	return redirect('master-tipu', tipu=tipu)
