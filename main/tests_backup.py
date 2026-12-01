"""Teste backup / restore database (pájina Administrasaun)."""
import gzip
import shutil
import tempfile
from unittest import mock
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from config.rbac import SEKRETARIADU, ADMIN, INVESTIGADOR
from config.testing import setup_master, make_user, PASSWORD
from custom.models import Munisipiu
from kazu.models import Kazu
from main import backup as B

PASTA = tempfile.mkdtemp()


@override_settings(BACKUP_DIR=PASTA)
class BackupTest(TestCase):
	@classmethod
	def tearDownClass(cls):
		super().tearDownClass()
		shutil.rmtree(PASTA, ignore_errors=True)

	def setUp(self):
		for f in B.pasta().glob('*'):
			f.unlink()
		setup_master()
		self.sek = make_user(SEKRETARIADU, email='sek@teste.tl', munisipiu_code='XXX')
		self.inv = make_user(INVESTIGADOR)
		self.client.force_login(self.sek)

	def test_kria_lista_download(self):
		self.client.post(reverse('backup-kria'))
		lista = B.lista()
		self.assertEqual((len(lista), lista[0]['tipu']), (1, 'manual'))
		r = self.client.get(reverse('backup-lista'))
		self.assertContains(r, lista[0]['naran'])
		r = self.client.get(reverse('backup-download', args=[lista[0]['naran']]))
		self.assertEqual(r.status_code, 200)
		dadus = gzip.decompress(b''.join(r.streaming_content))
		self.assertIn(b'"auth.user"', dadus)
		self.assertNotIn(b'"sessions.session"', dadus)

	def test_restore_presiza_konfirma_no_password(self):
		naran = B.kria('manual')
		liq = Munisipiu.objects.get(code='LIQ')
		Kazu.objects.create(munisipiu=liq, status='SYNCED', created_by=self.inv, kode='BK-3')
		self.client.post(reverse('backup-restore', args=[naran]), {'konfirma': 'RESTORE', 'password': 'sala'})
		self.client.post(reverse('backup-restore', args=[naran]), {'konfirma': 'restor', 'password': PASSWORD})
		self.assertTrue(Kazu.objects.filter(kode='BK-3').exists())         # la muda

	def test_upload_valida(self):
		r = self.client.post(reverse('backup-upload'), {'file': SimpleUploadedFile('x.json.gz', b'la-os-gzip')}, follow=True)
		self.assertContains(r, 'válidu')
		boa = (B.pasta() / B.kria('manual')).read_bytes()               # backup SIBAR loos
		self.client.post(reverse('backup-upload'), {'file': SimpleUploadedFile('b.json.gz', boa)}, follow=True)
		self.assertTrue(any(b['tipu'] == 'upload' for b in B.lista()))

	def test_naran_file_seguru(self):
		self.assertIsNone(B.file_backup('../settings.py'))
		self.assertEqual(self.client.get(reverse('backup-download', args=['x.json.gz'])).status_code, 404)

	def test_admin_no_investigador_labele(self):
		for u in (make_user(ADMIN), self.inv):
			self.client.force_login(u)
			self.assertEqual(self.client.get(reverse('backup-lista')).status_code, 403)
			self.assertEqual(self.client.post(reverse('backup-kria')).status_code, 403)

	def test_automatiku_fulan_no_tinan(self):
		from datetime import date
		with mock.patch('main.backup.timezone.localdate', return_value=date(2027, 1, 1)):
			B.automatiku()
		self.assertEqual(sorted(b['tipu'] for b in B.lista() if b['formatu'] == 'json'), ['fulan', 'loron', 'tinan'])
		if B.sql_disponivel()[0]:
			self.assertEqual(sorted(b['tipu'] for b in B.lista() if b['formatu'] == 'sql'), ['fulan', 'loron', 'tinan'])

	def test_backup_sql(self):
		if not B.sql_disponivel()[0]:
			self.skipTest('programa SQL la iha')
		self.client.post(reverse('backup-kria'), {'formatu': 'sql'})
		b = B.lista()[0]
		self.assertEqual((b['formatu'], b['tipu']), ('sql', 'manual'))
		self.assertTrue(b['naran'].endswith('.sql.gz'))
		testu = gzip.decompress((B.pasta() / b['naran']).read_bytes())
		self.assertIn(b'kazu_kazu', testu)
		self.assertContains(self.client.get(reverse('backup-lista') + '?formatu=sql'), b['naran'])
		self.assertNotContains(self.client.get(reverse('backup-lista') + '?formatu=json'), b['naran'])
		# upload SQL: loos aseita, SQL seluk rejeita
		self.client.post(reverse('backup-upload'), {'file': SimpleUploadedFile('b.sql.gz', (B.pasta() / b['naran']).read_bytes())})
		self.assertTrue(any(x['tipu'] == 'upload' and x['formatu'] == 'sql' for x in B.lista()))
		r = self.client.post(reverse('backup-upload'), {'file': SimpleUploadedFile('x.sql.gz', gzip.compress(b'SELECT 1;'))}, follow=True)
		self.assertContains(r, 'SQL')

	def test_sql_la_disponivel(self):
		with mock.patch('main.backup.sql_disponivel', return_value=(False, 'pg_dump la iha')):
			r = self.client.post(reverse('backup-kria'), {'formatu': 'sql'}, follow=True)
		self.assertContains(r, 'pg_dump la iha')
		self.assertEqual(B.lista(), [])

	def test_roda_limite(self):
		with mock.patch.dict(B.BACKUP_RAI, {'manual': 2}):
			for i in range(3):
				with mock.patch('main.backup._naran', return_value=f'sibar-2026120{i+1}-100000-manual.json.gz'):
					B.kria('manual')
		self.assertEqual(len(B.lista()), 2)


@override_settings(BACKUP_DIR=PASTA)
class BackupRestoreTest(TransactionTestCase):
	# restore loos (flush + loaddata) iha transaksaun rasik — hanesan iha servidor (PostgreSQL: TRUNCATE)
	def setUp(self):
		for f in B.pasta().glob('*'):
			f.unlink()
		setup_master()
		self.sek = make_user(SEKRETARIADU, email='sek@teste.tl', munisipiu_code='XXX')
		self.inv = make_user(INVESTIGADOR)
		self.client.force_login(self.sek)

	def test_restore_fila_dadus(self):
		liq = Munisipiu.objects.get(code='LIQ')
		Kazu.objects.create(munisipiu=liq, status='SYNCED', created_by=self.inv, kode='BK-1')
		naran = B.kria('manual')
		Kazu.objects.create(munisipiu=liq, status='SYNCED', created_by=self.inv, kode='BK-2')   # hafoin backup
		Kazu.objects.filter(kode='BK-1').delete()
		r = self.client.post(reverse('backup-restore', args=[naran]), {'konfirma': 'RESTORE', 'password': PASSWORD})
		self.assertContains(r, 'Restore')
		self.assertTrue(Kazu.objects.filter(kode='BK-1').exists())         # fila mai
		self.assertFalse(Kazu.objects.filter(kode='BK-2').exists())        # dadus hafoin backup lakon
		self.assertTrue(any(b['tipu'] == 'molok-restore' for b in B.lista()))   # backup seguransa

	def test_restore_sql_postgresql(self):
		if B._motor() != 'postgresql' or not B._exe('psql', 'PSQL'):
			self.skipTest('presiza PostgreSQL + psql')
		liq = Munisipiu.objects.get(code='LIQ')
		Kazu.objects.create(munisipiu=liq, status='SYNCED', created_by=self.inv, kode='SQ-1')
		naran = B.kria('manual', formatu='sql')
		Kazu.objects.create(munisipiu=liq, status='SYNCED', created_by=self.inv, kode='SQ-2')
		Kazu.objects.filter(kode='SQ-1').delete()
		r = self.client.post(reverse('backup-restore', args=[naran]), {'konfirma': 'RESTORE', 'password': PASSWORD})
		self.assertContains(r, 'Restore')
		self.assertTrue(Kazu.objects.filter(kode='SQ-1').exists())
		self.assertFalse(Kazu.objects.filter(kode='SQ-2').exists())
		from django.contrib.auth.models import User
		maks = User.objects.order_by('-pk').first().pk
		self.assertGreater(make_user(ADMIN, email='foun@teste.tl').pk, maks)   # sequence OK hafoin restore
