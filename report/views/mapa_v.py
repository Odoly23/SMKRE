from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.shortcuts import render
from django.urls import reverse
from django.utils.translation import gettext as _
from config.decorators import allowed_users
from config.rbac import ROLE_DASHBOARD
from custom.models import Munisipiu, TipuKonflitu
from kazu.models import Evidensia, STATUS_CHOICES, DESIZAUN_RBR_CHOICES
from report.utils import report_queryset, STATUS_RELATORIU

MAPA_MAX_PIN = 3000
# Kór ikon kada status kazu (urjente = mean)
# Kór ikon kada Desizaun RbR (laiha desizaun = grey)
KOR_DESIZAUN = {'MONITORIZASAUN': 'blue', 'ADVOKASIA': 'violet', 'ARKIVU': 'green'}


# hare mapa konflitu rai: pin kada kazu (iha GPS) + hotspot total kazu kada munisípiu
@login_required
@allowed_users(allowed_roles=ROLE_DASHBOARD)
def reportMapa(request):
	group = request.user.groups.all()[0].name
	status_label = dict(STATUS_CHOICES)
	kazu = report_queryset(request)

	# Popup kada pin: kria iha Python dala ida (lalais liu loop template ba pin 3000) → JSON
	pontu = _pontu(kazu)

	# Hotspot: total kazu kada munisípiu (order_by(): Meta.ordering la tama iha GROUP BY)
	total = {r['munisipiu']: r['n'] for r in kazu.order_by().values('munisipiu').annotate(n=Count('id', distinct=True))}
	munobjects = [(m, total.get(m.pk, 0)) for m in Munisipiu.active.all()]

	context = {
		'group': group, "page": "mapa",
		'pontu': pontu, 'munobjects': munobjects,
		'status_kazu_list': [(code, label, KOR_DESIZAUN.get(code, 'grey')) for code, label in DESIZAUN_RBR_CHOICES] + [('', _('Seidauk iha desizaun'), 'grey')],
		'munisipiu_list': Munisipiu.active.all(), 'tipu_list': TipuKonflitu.active.all(),
		'status_list': [(s, status_label[s]) for s in STATUS_RELATORIU],
		'link_antes': [{'link_name': 'report-dash', 'link_text': _('Dashboard')}],
		'title': _('Mapa Konflitu Rai'), 'legend': _('Mapa Konflitu Rai — Timor-Leste')
	}
	return render(request, 'report/mapa.html', context)


# dadus pin (testu mentah) — popup kria iha browser (kazu_maps.html, ho escape)
# values() + query ketak (la kria objetu Kazu 3000 ho kampu hotu) → lalais liu
def _pontu(kazu):
	from collections import defaultdict
	from django.db.models import Sum
	from kazu.models import Kazu, UmaKainAfetada
	rows = list(kazu.exclude(latitude=None).exclude(longitude=None).values(
		'pk', 'latitude', 'longitude', 'kode', 'urjente', 'status', 'segimentu__desizaun_rbr',
		'suku__name', 'postu__name', 'munisipiu__name')[:MAPA_MAX_PIN])
	ids = [r['pk'] for r in rows]
	tipus = defaultdict(list)
	for k, n in Kazu.tipu_konflitu.through.objects.filter(kazu_id__in=ids).order_by('tipukonflitu__name').values_list('kazu_id', 'tipukonflitu__name'):
		tipus[k].append(n)
	uma = dict(UmaKainAfetada.objects.filter(kazu_id__in=ids).order_by().values('kazu_id').annotate(s=Sum('uma_kain')).values_list('kazu_id', 's'))
	storage = Evidensia._meta.get_field('file').storage
	foto = {}
	for k, f in Evidensia.objects.filter(kazu_id__in=ids, tipu=Evidensia.FOTO).exclude(file='').values_list('kazu_id', 'file'):
		foto.setdefault(k, f)                             # foto dahuluk (Meta.ordering Evidensia)
	status_label, des_label = dict(STATUS_CHOICES), dict(DESIZAUN_RBR_CHOICES)
	rez = []
	for r in rows:
		pk, des = r['pk'], r['segimentu__desizaun_rbr'] or ''
		rez.append([float(r['latitude']), float(r['longitude']), r['kode'] or '', bool(r['urjente']),
			storage.url(foto[pk]) if pk in foto else '', str(pk),
			', '.join(r[c] for c in ('suku__name', 'postu__name', 'munisipiu__name') if r[c]),
			', '.join(tipus.get(pk, [])), uma.get(pk) or 0, des, str(des_label.get(des, '')),
			str(status_label.get(r['status'], r['status']))])
	ZERO = '00000000-0000-0000-0000-000000000000'
	return {'url': reverse('kazu-detail', args=[ZERO]).replace(ZERO, '{pk}'), 'p': rez,
		'l': {'fatin': _('Fatin'), 'tipu': _('Tipu'), 'uma': _('Uma-kain'), 'des': _('Desizaun RbR'),
			'st': _('Status Dadus'), 'det': _('Haree Detalla')}}
