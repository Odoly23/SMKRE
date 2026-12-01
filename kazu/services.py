"""
Fluxu status kazu (fatin IDA deit). View web no API sinkron (faze 4) uza funsaun hanesan.

	Investigadór:  Rascunho / Iha Terrenu / Hein Sinál / Rejeitadu ──haruka──▶ Hein Verifikasaun
	Admin:         Hein Verifikasaun ──Verifika──▶ Verifikadu
	Superadmin:    Verifikadu ──Aprova──▶ Aprovadu          (Aprova xave to'o Admin verifika)
	Admin/Super:   Aprovadu ──Remata──▶ Remata
	Admin/Super:   Hein Verifikasaun ──Rejeita──▶ Rejeitadu   (xave hafoin verifika)
	               Rejeitadu: Verifika xave to'o Investigadór haruka fali
	Admin/Super:   Hein Verifikasaun / Rejeitadu ──Kansela──▶ Kanseladu (final: butaun hotu xave)
"""
import logging
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from config.rbac import ROLE_PORTAL, ROLE_VERIFIKA, ROLE_APROVA, ROLE_REJEITA, ROLE_REMATA, ROLE_STATUS_KAZU, ROLE_FOLLOWUP, \
	ADMIN, SUPERADMIN, INVESTIGADOR, SEKRETARIADU
from kazu.models import Kazu, KazuHistoria, STATUS_EDITABLE, STATUS_KAZU_CHOICES, \
	ONGOING, DRAFT, SYNCED, VERIFIED, APPROVED, COMPLETED, REJECTED, CANCELED, FOLLOWUP, STATUS_CHOICES
from notification.utils import kirim_notif, kirim_notif_role
from users.auth_utils import c_user_group, c_user_pesoal

logger = logging.getLogger('smkre.sinkron')
STATUS_LABEL = dict(STATUS_CHOICES)   # label lazy: tradus bainhira hatudu

# aksaun: (status orijen permite, status foun, role permite, razaun obrigatóriu)
ACTIONS = {
	'verifika': ([SYNCED], VERIFIED, ROLE_VERIFIKA, False),
	'aprova':   ([VERIFIED], APPROVED, ROLE_APROVA, False),
	'remata':   ([APPROVED], COMPLETED, ROLE_REMATA, False),
	'rejeita':  ([SYNCED], REJECTED, ROLE_REJEITA, True),
	'kansela':  ([SYNCED, REJECTED], CANCELED, ROLE_REJEITA, True),
}


# aksaun ne'ebé utilizador ida bele halo agora (butaun ativu de'it)
def available_actions(user, kazu):
	return [b['action'] for b in action_buttons(user, kazu) if b['ativu']]


# tanba sá butaun ida xave — hatudu iha okos butaun (HP la iha tooltip)
def _razaun_xave(action, status):
	if status == CANCELED:
		return _('Kazu kanseladu — final.')
	if status == COMPLETED:
		return _('Kazu remata ona.')
	if status == FOLLOWUP:
		return _('Hein Investigadór halo follow-up no haruka fali.')
	if action == 'verifika':
		if status == REJECTED:
			return _('Hein Investigadór hadia no haruka fali.')
		if status in STATUS_EDITABLE:
			return _('Investigadór seidauk haruka.')
		return _('Verifika ona.')
	if action == 'aprova':
		if status == SYNCED or status in STATUS_EDITABLE:
			return _('Hein Admin verifika uluk.')
		return _('Aprova ona.')
	if action == 'remata':
		return _('Hein aprovasaun Superadmin.')
	if action == 'rejeita':
		if status == REJECTED:
			return _('Rejeita ona — hein Investigadór haruka fali.')
		if status in STATUS_EDITABLE:
			return _('Investigadór seidauk haruka.')
		return _('Xave: kazu verifika ona.')
	if action == 'kansela':
		if status in STATUS_EDITABLE:
			return _('Investigadór seidauk haruka.')
		return _('Xave: kazu verifika ona.')
	return ''


# butaun hotu ba papel utilizador: [{'action','ativu','presiza_nota','razaun'}];
# butaun la ativu sei hatudu (xave) ho razaun, atu utilizador hatene tanba sá
def action_buttons(user, kazu):
	group = c_user_group(user)
	buttons = []
	for action, (orijen, _foun, roles, presiza_nota) in ACTIONS.items():
		if group not in roles:
			continue
		ativu = kazu.status in orijen
		buttons.append({'action': action, 'ativu': ativu, 'presiza_nota': presiza_nota,
			'razaun': '' if ativu else _razaun_xave(action, kazu.status)})
	return buttons


FOKAL_ORGANIZASAUN = 'Rede ba Rai'


# enxe Fokal Point RbR = Investigadór ne'ebé input kazu (ka simu follow-up); Admin bele muda iha Segimentu
def enxe_fokal(kazu, user, force=False):
	from django.conf import settings
	from kazu.models import KazuSegimentu
	seg, _c = KazuSegimentu.objects.get_or_create(kazu=kazu)
	if seg.fokal_naran and not force:
		return seg
	pesoal = c_user_pesoal(user)
	seg.fokal_naran = ((pesoal.name if pesoal else '') or user.get_full_name() or user.username)[:150]
	seg.fokal_telemovel = ((pesoal.phone if pesoal else '') or '')[:50]
	seg.fokal_organizasaun = FOKAL_ORGANIZASAUN
	seg.fokal_enderesu = settings.PORTAL_ENDERESU[:255]
	if not seg.fokal_tipu:
		seg.fokal_tipu = 'SEKRETARIADU'
	seg.save()
	return seg


# URL ba pájina detalla kazu
def kazu_url(kazu):
	return reverse('kazu-detail', args=[kazu.pk])


# rejista rejistu istória kazu (se, bainhira, status antes→foun, razaun)
def _historia(kazu, user, antes, foun, nota='', tipu=KazuHistoria.DADUS):
	return KazuHistoria.objects.create(kazu=kazu, user=user, status_antes=antes, status_foun=foun, nota=nota, tipu=tipu)


def muda_portal(kazu, user, konsentimentu, publika, nota=''):
	"""Admin / Superadmin: konsentimentu + hatudu kazu iha portal públiku (agregadu). Portal la depende ba konsentimentu
	— hanesan input manuál: kazu hotu mosu, exetu marka "La publika"."""
	if c_user_group(user) not in ROLE_PORTAL:
		raise PermissionDenied
	konsentimentu, publika = bool(konsentimentu), bool(publika)
	if kazu.konsentimentu == konsentimentu and kazu.la_publika == (not publika):
		return False
	kazu.konsentimentu, kazu.la_publika = konsentimentu, not publika
	kazu.save(update_fields=['konsentimentu', 'la_publika', 'updated_at'])
	testu = _('Portal públiku: konsentimentu %(k)s · %(p)s') % {
		'k': _('Sin') if konsentimentu else _('Lae'), 'p': _('hatudu iha portal') if publika else _('la hatudu iha portal')}
	_historia(kazu, user, kazu.status, kazu.status, testu + (f' · {nota}' if nota else ''), tipu=KazuHistoria.EDITA)
	return True


# jera ID Kazu: RbR-<númeru>-<Munisípiu>-<Postu>-<Suku>-<Aldeia> (kazu/kode.py).
# Númeru: "Numeru kazu" RBR/n (pasta fíziku) se iha no seidauk uza; la'ós → kontador global (xave, la iha duplikadu)
def generate_kode(kazu):
	from kazu import kode as K
	from kazu.models import KazuKontador
	kont = KazuKontador.objects.select_for_update().filter(naran='kazu').first()
	if kont is None:
		maks = K.numeru_maks(Kazu.objects.exclude(referensia_rbr=None).values_list('referensia_rbr', flat=True),
			Kazu.objects.filter(kode__istartswith='RbR-').values_list('kode', flat=True))
		kont, _c = KazuKontador.objects.get_or_create(naran='kazu', defaults={'last': maks})
		kont = KazuKontador.objects.select_for_update().get(pk=kont.pk)
	uza = lambda n: Kazu.objects.filter(Q(kode__istartswith=K.prefiksu(n)) | Q(referensia_rbr__iexact=f'RBR/{n}')) \
		.exclude(pk=kazu.pk).exists()
	n = K.numeru_ref(kazu.referensia_rbr)
	if n is None or uza(n):
		n = kont.last + 1
		while uza(n):
			n += 1
	kont.last = max(kont.last, n)
	kont.save(update_fields=['last'])
	nome = lambda o: o.name if o else None
	return K.formatu(n, nome(kazu.munisipiu), nome(kazu.postu), nome(kazu.suku), nome(kazu.aldeia))


# atualiza kampu automátiku: urjente = iha nesesidade; Rascunho → Iha Terrenu bainhira iha GPS + foto
def refresh_auto_fields(kazu):
	urjente = kazu.nesesidade.exists()
	fields = []
	if kazu.urjente != urjente:
		kazu.urjente = urjente
		fields.append('urjente')
	if kazu.status == DRAFT and kazu.latitude is not None and kazu.foto_count() > 0:
		kazu.status = ONGOING
		fields.append('status')
	if fields:
		kazu.save(update_fields=fields)


# kondisaun minimu antes haruka ba Admin (validasaun Anexu A.9); erru → ValidationError
def validate_submit(kazu):
	erru = []
	if not kazu.konsentimentu:
		erru.append(_('Konsentimentu obrigatóriu.'))
	if kazu.latitude is None or kazu.longitude is None:
		erru.append(_('Koordenada GPS obrigatóriu.'))
	if not kazu.tipu_konflitu.exists():
		erru.append(_('Hili tipu konflitu rai.'))
	if not kazu.data_relatoriu and not kazu.tinan_simu:
		erru.append(_('Hakerek Data Simu ka Tinan Simu Kazu iha RbR.'))
	for campo, label in (('postu', _('Postu Administrativu')), ('suku', _('Suku'))):
		if not getattr(kazu, campo):
			erru.append(_('%(campo)s obrigatóriu.') % {'campo': label})
	if erru:
		raise ValidationError(erru)


# Investigadór haruka kazu → Hein Verifikasaun + notifikasaun ba Admin no Superadmin (+ avizu duplikadu)
@transaction.atomic
def submit_kazu(kazu, user):
	kazu = Kazu.objects.select_for_update().get(pk=kazu.pk)
	if user.id not in (kazu.created_by_id, kazu.followup_ba_id):
		raise PermissionDenied
	if kazu.status not in STATUS_EDITABLE:
		raise ValidationError(_('Kazu ne\'e haruka ona.'))
	validate_submit(kazu)
	antes = kazu.status
	if not kazu.kode:
		kazu.kode = generate_kode(kazu)
	kazu.status = SYNCED
	kazu.synced_at = timezone.now()
	kazu.save(update_fields=['kode', 'status', 'synced_at'])
	nota = {REJECTED: _('Haruka fali hafoin hadia'), FOLLOWUP: _('Haruka fali hafoin follow-up')}.get(antes, '')
	_historia(kazu, user, antes, SYNCED, nota)
	pesoal = c_user_pesoal(user)
	from kazu.duplikadu import duplikadu_testu
	dup = duplikadu_testu(kazu)

	def msg():
		text = _('Kazu foun %(kode)s husi %(naran)s · %(mun)s') % {
			'kode': kazu.kode, 'naran': pesoal.name if pesoal else user.username, 'mun': kazu.munisipiu.name}
		return text + (' · ⚠ ' + _('Posivel duplikadu: %(lista)s') % {'lista': ', '.join(dup[:2])} if dup else '')[:255]
	transaction.on_commit(lambda: kirim_notif_role([ADMIN, SUPERADMIN, SEKRETARIADU], 'KAZU_FOUN', msg, url=kazu_url(kazu),
		actor=user, urgent=kazu.urjente, email=True))
	logger.info(f'Kazu haruka: {kazu.kode} husi {user.username}')
	return kazu


# muda status kazu: Verifika / Aprova / Remata / Rejeita / Kansela (+ notifikasaun)
@transaction.atomic
def change_status(kazu, user, action, nota=''):
	if action not in ACTIONS:
		raise ValidationError(_('Aksaun la validu.'))
	orijen, foun, roles, presiza_nota = ACTIONS[action]
	kazu = Kazu.objects.select_for_update().get(pk=kazu.pk)
	if c_user_group(user) not in roles:
		raise PermissionDenied
	if kazu.status not in orijen:
		raise ValidationError(_('Aksaun ne\'e la permite ba status %(status)s.') % {'status': STATUS_LABEL[kazu.status]})
	nota = (nota or '').strip()
	if presiza_nota and len(nota) < 5:
		raise ValidationError(_('Favor hakerek razaun (minimu karakter 5).'))
	antes = kazu.status
	kazu.status = foun
	fields = ['status']
	if foun == VERIFIED:
		kazu.verified_by, kazu.verified_at = user, timezone.now()
		fields += ['verified_by', 'verified_at']
	if foun == APPROVED:
		kazu.approved_by, kazu.approved_at = user, timezone.now()
		fields += ['approved_by', 'approved_at']
	kazu.save(update_fields=fields)
	_historia(kazu, user, antes, foun, nota)

	# Notifikasaun
	def msg():
		text = _('Kazu %(kode)s: %(status)s') % {'kode': kazu.kode, 'status': dict(STATUS_CHOICES)[foun]}
		return f'{text} — {nota}' if nota else text
	url = kazu_url(kazu)
	transaction.on_commit(lambda: kirim_notif(kazu.created_by, 'KAZU_STATUS', msg, url=url, actor=user,
		urgent=(foun == REJECTED), email=True))
	if kazu.followup_ba_id and kazu.followup_ba_id != kazu.created_by_id:      # Investigadór follow-up mós simu
		transaction.on_commit(lambda: kirim_notif(kazu.followup_ba, 'KAZU_STATUS', msg, url=url, actor=user,
			urgent=(foun == REJECTED), email=True))
	if foun == VERIFIED:
		msg_sa = lambda: _('Kazu %(kode)s verifika ona husi Admin. Hein ita-nia aprovasaun.') % {'kode': kazu.kode}
		transaction.on_commit(lambda: kirim_notif_role([SUPERADMIN, SEKRETARIADU], 'KAZU_STATUS', msg_sa, url=url, actor=user,
			urgent=kazu.urjente, email=True))
	logger.info(f'Kazu {kazu.kode}: {antes} → {foun} husi {user.username}')
	return kazu


@transaction.atomic
def muda_desizaun(kazu, user, desizaun, nota=''):
	"""Desizaun RbR ba kazu (Arkivu · Monitorizasaun · Advokasia ativu) — troka Status Kazu tuan.
	Advokasia ativu → ekipa legál simu notifikasaun (kazu tama iha Kazu Legál)."""
	from kazu.models import KazuSegimentu, DESIZAUN_RBR_CHOICES, ADVOKASIA
	if c_user_group(user) not in ROLE_STATUS_KAZU:
		raise PermissionDenied
	if desizaun not in dict(DESIZAUN_RBR_CHOICES):
		raise ValidationError(_('Desizaun RbR la validu.'))
	if kazu.status not in (VERIFIED, APPROVED, COMPLETED, FOLLOWUP):
		raise ValidationError(_('Kazu tenke verifika uluk.'))
	seg, _c = KazuSegimentu.objects.get_or_create(kazu=kazu)
	antes = seg.desizaun_rbr
	if antes == desizaun:
		return kazu
	seg.desizaun_rbr, seg.updated_by = desizaun, user
	seg.save(update_fields=['desizaun_rbr', 'updated_by', 'updated_at'])
	kazu.__dict__.pop('_sek_cache', None)
	_historia(kazu, user, antes, desizaun, nota, tipu=KazuHistoria.KAZU)
	if desizaun == ADVOKASIA:
		from legal.services import notifika_aksaun_legal      # import iha laran: evita import sirkulár
		notifika_aksaun_legal(kazu, user)
	return kazu


# ══════════════ FOLLOW-UP (tuun fali ba terrenu) ══════════════
STATUS_FOLLOWUP_ORIJEN = (VERIFIED, APPROVED)


# Investigadór ativu iha munisípiu kazu nian (bele simu follow-up)
def investigador_followup(kazu):
	from django.contrib.auth.models import User
	from django.db.models import Q
	return User.objects.filter(Q(pesoaluser__pesoal__munisipiu=kazu.munisipiu) | Q(pesoaluser__pesoal__munisipiu_2=kazu.munisipiu),
		groups__name=INVESTIGADOR, is_active=True).select_related('pesoaluser__pesoal').distinct().order_by('pesoaluser__pesoal__name')


# bele halo follow-up? (papél follow-up no status Verifikadu/Aprovadu)
def can_followup(user, kazu):
	return c_user_group(user) in ROLE_FOLLOWUP and kazu.status in STATUS_FOLLOWUP_ORIJEN


# loke fali kazu → Investigadór tuun ba terrenu (survei foun), edita, haruka fali → Verifika → Aprova
@transaction.atomic
def followup_kazu(kazu, user, investigador, nota):
	kazu = Kazu.objects.select_for_update().get(pk=kazu.pk)
	if c_user_group(user) not in ROLE_FOLLOWUP:
		raise PermissionDenied
	if kazu.status not in STATUS_FOLLOWUP_ORIJEN:
		raise ValidationError(_('Follow-up bele halo de\'it ba kazu Verifikadu ka Aprovadu.'))
	nota = (nota or '').strip()
	if len(nota) < 5:
		raise ValidationError(_('Favor hakerek instrusaun follow-up (minimu karakter 5).'))
	if investigador is None or not investigador_followup(kazu).filter(pk=investigador.pk).exists():
		raise ValidationError(_('Hili Investigadór ativu husi munisípiu kazu nian.'))
	antes = kazu.status
	kazu.status, kazu.followup_ba, kazu.followup_at = FOLLOWUP, investigador, timezone.now()
	kazu.save(update_fields=['status', 'followup_ba', 'followup_at'])
	pesoal = c_user_pesoal(investigador)
	naran = pesoal.name if pesoal else investigador.username
	_historia(kazu, user, antes, FOLLOWUP, _('Follow-up ba %(naran)s: %(nota)s') % {'naran': naran, 'nota': nota})
	enxe_fokal(kazu, investigador, force=True)            # Fokal point = Investigadór follow-up
	url = kazu_url(kazu)
	msg = lambda: _('Follow-up: kazu %(kode)s — tuun fali ba terrenu. %(nota)s') % {'kode': kazu.kode, 'nota': nota}
	transaction.on_commit(lambda: kirim_notif(investigador, 'KAZU_STATUS', msg, url=url, actor=user, urgent=True, email=True))
	logger.info(f'Follow-up kazu {kazu.kode} ba {investigador.username} husi {user.username}')
	return kazu


# Admin/Superadmin konfirma kazu rua la'ós hanesan → avizu duplikadu la mosu tan ba par ne'e
@transaction.atomic
def marka_la_os_duplikadu(kazu, user, outro):
	from config.rbac import ROLE_DUPLIKADU
	if c_user_group(user) not in ROLE_DUPLIKADU:
		raise PermissionDenied
	if kazu.pk == outro.pk:
		raise ValidationError(_('Kazu hanesan.'))
	kazu.duplikadu_la_os.add(outro)
	for a, b in ((kazu, outro), (outro, kazu)):
		_historia(a, user, a.status, a.status, _("La'ós duplikadu ho %(kode)s") % {'kode': b}, tipu=KazuHistoria.EDITA)
	logger.info(f"La'ós duplikadu: {kazu} / {outro} husi {user.username}")
