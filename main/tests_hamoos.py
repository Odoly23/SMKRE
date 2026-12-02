"""Teste hamoos (Superadmin de'it): Lixeira (soft delete) → restore ka hamoos permanente; konta bloku (axes)."""
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from config.rbac import SUPERADMIN, ADMIN, INVESTIGADOR
from config.testing import setup_master, make_user
from custom.models import Munisipiu
from kazu.models import Kazu, KazuHistoria
from legal.models import NotaLegal
from users.models import Pesoal


class HamoosTest(TestCase):
	def setUp(self):
		setup_master()
		self.sa = make_user(SUPERADMIN, email='sa@teste.tl')
		self.adm = make_user(ADMIN)
		self.inv = make_user(INVESTIGADOR)
		self.liq = Munisipiu.objects.get(code='LIQ')

	def kazu(self):
		k = Kazu.objects.create(munisipiu=self.liq, status='SYNCED', created_by=self.inv, kode='H-1', synced_at=timezone.now())
		KazuHistoria.objects.create(kazu=k, user=self.inv, status_antes='DRAFT', status_foun='SYNCED')
		return k

	def url(self, tipu, pk):
		return reverse('hamoos', args=[tipu, pk])

	def permanente(self, tipu, pk):
		self.client.post(self.url(tipu, pk))                                  # pasu 1: Lixeira
		return self.client.post(reverse('lixeira-permanente', args=[tipu, pk]))   # pasu 2: permanente

	def test_admin_labele(self):
		k = self.kazu()
		self.client.force_login(self.adm)
		self.assertEqual(self.client.post(self.url('kazu', k.pk)).status_code, 403)
		self.assertTrue(Kazu.objects.filter(pk=k.pk).exists())

	def test_get_la_hamoos(self):
		k = self.kazu()
		self.client.force_login(self.sa)
		self.assertEqual(self.client.get(self.url('kazu', k.pk)).status_code, 405)
		self.assertTrue(Kazu.objects.filter(pk=k.pk).exists())

	def test_superadmin_hamoos_kazu_ho_nota_legal(self):
		k = self.kazu()
		NotaLegal.objects.create(kazu=k, tipu=NotaLegal.TIPU_CHOICES[0][0], testu='Nota', created_by=self.sa)
		self.client.force_login(self.sa)
		r = self.permanente('kazu', k.pk)
		self.assertRedirects(r, reverse('lixeira'), fetch_redirect_response=False)
		self.assertFalse(Kazu.todos.filter(pk=k.pk).exists())
		self.assertFalse(NotaLegal.objects.exists())

	def test_hamoos_utilizador_sein_dadus(self):
		adm2 = make_user(ADMIN, email='adm2@teste.tl')
		p = adm2.pesoaluser.pesoal
		self.client.force_login(self.sa)
		self.permanente('utilizador', p.uuid)
		self.assertFalse(User.objects.filter(pk=adm2.pk).exists())
		self.assertFalse(Pesoal.todos.filter(pk=p.pk).exists())

	def test_utilizador_ho_kazu_muda_ba_superadmin(self):
		k = self.kazu()
		p = self.inv.pesoaluser.pesoal
		self.client.force_login(self.sa)
		self.permanente('utilizador', p.uuid)
		self.assertFalse(User.objects.filter(pk=self.inv.pk).exists())
		k.refresh_from_db()
		self.assertEqual(k.created_by, self.sa)                      # kazu la lakon: muda ba Superadmin
		self.assertTrue(k.historia.filter(nota__contains='hamoos').exists())

	def test_labele_hamoos_an_rasik(self):
		self.client.force_login(self.sa)
		self.client.post(self.url('utilizador', self.sa.pesoaluser.pesoal.uuid))
		self.assertTrue(User.objects.filter(pk=self.sa.pk).exists())

	def test_butaun_superadmin_deit(self):
		k = self.kazu()
		self.client.force_login(self.sa)
		self.assertContains(self.client.get(reverse('kazu-detail', args=[k.pk])), self.url('kazu', k.pk))
		self.client.force_login(self.adm)
		self.assertNotContains(self.client.get(reverse('kazu-detail', args=[k.pk])), self.url('kazu', k.pk))


class LixeiraTest(TestCase):
	def setUp(self):
		setup_master()
		self.sa = make_user(SUPERADMIN, email='sa@teste.tl')
		self.adm = make_user(ADMIN)
		self.inv = make_user(INVESTIGADOR)
		self.k = Kazu.objects.create(munisipiu=Munisipiu.objects.get(code='LIQ'), status='SYNCED', created_by=self.inv, kode='LX-1', synced_at=timezone.now())

	def test_hamoos_ba_lixeira_subar_no_restore(self):
		from publiku.services import portal_queryset
		self.client.force_login(self.sa)
		self.client.post(reverse('hamoos', args=['kazu', self.k.pk]))
		self.assertFalse(Kazu.objects.filter(pk=self.k.pk).exists())        # subar husi lista / relatóriu
		self.assertTrue(Kazu.todos.filter(pk=self.k.pk, hamoos_iha__isnull=False).exists())   # sei iha
		self.assertFalse(portal_queryset().filter(pk=self.k.pk).exists())
		self.client.force_login(self.adm)                                      # utilizador seluk la haree
		self.assertEqual(self.client.get(reverse('kazu-detail', args=[self.k.pk])).status_code, 404)
		self.assertNotContains(self.client.get(reverse('kazu-list')), 'LX-1')
		self.assertEqual(self.client.get(reverse('lixeira')).status_code, 403)
		self.client.force_login(self.sa)                                       # Superadmin haree iha Lixeira
		self.assertContains(self.client.get(reverse('lixeira')), 'LX-1')
		self.client.post(reverse('lixeira-restore', args=['kazu', self.k.pk]))
		self.assertTrue(Kazu.objects.filter(pk=self.k.pk).exists())         # fila fali
		self.assertEqual(self.client.get(reverse('lixeira')).context['total'], 0)

	def test_id_iha_lixeira_la_uza_fali(self):
		from kazu.kode import sujere_id, numeru_ikus
		Kazu.todos.filter(pk=self.k.pk).update(hamoos_iha=timezone.now(), kode='RbR-50-Liquiça')
		self.assertEqual(numeru_ikus()[0], 50)
		self.assertEqual(sujere_id('RbR-50-Liquiça')[0], 'RbR-51-Liquiça')

	def test_utilizador_ba_lixeira_labele_login_no_restore(self):
		p = self.inv.pesoaluser.pesoal
		self.client.force_login(self.sa)
		self.client.post(reverse('hamoos', args=['utilizador', p.uuid]))
		self.inv.refresh_from_db()
		self.assertFalse(self.inv.is_active)
		self.assertFalse(Pesoal.objects.filter(pk=p.pk).exists())
		self.assertTrue(Kazu.objects.filter(pk=self.k.pk).exists())          # nia kazu la muda
		self.client.post(reverse('lixeira-restore', args=['utilizador', p.uuid]))
		self.inv.refresh_from_db()
		self.assertTrue(self.inv.is_active)

	def test_backup_inklui_lixeira(self):
		import gzip, json, tempfile
		from django.test import override_settings
		from main import backup as B
		Kazu.todos.filter(pk=self.k.pk).update(hamoos_iha=timezone.now())
		with override_settings(BACKUP_DIR=tempfile.mkdtemp()):
			naran = B.kria('manual')
			dadus = json.loads(gzip.decompress((B.pasta() / naran).read_bytes()))
		self.assertTrue(any(d['model'] == 'kazu.kazu' and d['fields'].get('kode') == 'LX-1' for d in dadus))


class KontaBlokuTest(TestCase):
	def setUp(self):
		from axes.models import AccessAttempt
		setup_master()
		self.sa = make_user(SUPERADMIN, email='sa@teste.tl')
		self.inv = make_user(INVESTIGADOR)
		AccessAttempt.objects.create(username=self.inv.username, ip_address='10.0.0.5', user_agent='x', http_accept='x',
			path_info='/Tama-Lai/', get_data='', post_data='', failures_since_start=5)

	def test_sekretariadu_loke_konta_bloku(self):
		from axes.models import AccessAttempt
		from config.rbac import SEKRETARIADU
		self.client.force_login(make_user(SEKRETARIADU, email='sek@teste.tl'))
		r = self.client.get(reverse('user-bloku'))
		self.assertContains(r, self.inv.username)
		self.client.post(reverse('user-bloku-loke'), {'username': self.inv.username})
		self.assertFalse(AccessAttempt.objects.filter(username=self.inv.username).exists())

	def test_investigador_no_admin_labele(self):
		for u in (self.inv, make_user(ADMIN)):
			self.client.force_login(u)
			self.assertEqual(self.client.get(reverse('user-bloku')).status_code, 403)
			self.assertEqual(self.client.post(reverse('user-bloku-loke'), {'username': self.inv.username}).status_code, 403)


class PortalVerifikaduTest(TestCase):
	# portal públiku: kazu Verifikadu / Aprovadu / Remata de'it
	def test_hein_verifikasaun_la_tama(self):
		from publiku.services import portal_queryset
		setup_master()
		inv = make_user(INVESTIGADOR)
		liq = Munisipiu.objects.get(code='LIQ')
		k = {st: Kazu.objects.create(munisipiu=liq, status=st, created_by=inv, kode=f'P-{st}') for st in
			('DRAFT', 'SYNCED', 'VERIFIED', 'APPROVED', 'COMPLETED', 'REJECTED', 'FOLLOWUP', 'CANCELED')}
		self.assertEqual(set(portal_queryset().values_list('status', flat=True)), {'VERIFIED', 'APPROVED', 'COMPLETED'})
		self.assertFalse(k['SYNCED'].iha_portal)
		self.assertTrue(k['VERIFIED'].iha_portal)
		self.assertEqual(k['SYNCED'].portal_razaun, 'Seidauk verifika')
