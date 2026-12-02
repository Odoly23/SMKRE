import io
import shutil
import tempfile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from config.rbac import ADMIN, SUPERADMIN, INVESTIGADOR, ANALISTA, OFISIAL_LEGAL
from config.testing import setup_master, make_user
from custom.models import Munisipiu, PostuAdministrativu, Suku, TipuKonflitu, NesesidadeUrjente, TipuAtor
from kazu.models import Kazu, Evidensia, KazuHistoria
from notification.models import Notification

MEDIA = tempfile.mkdtemp()


def jpg_bytes():
	buf = io.BytesIO()
	Image.new('RGB', (3000, 2000), (120, 160, 90)).save(buf, 'JPEG')
	return buf.getvalue()


@override_settings(MEDIA_ROOT=MEDIA)
class KazuBase(TestCase):
	@classmethod
	def tearDownClass(cls):
		super().tearDownClass()
		shutil.rmtree(MEDIA, ignore_errors=True)

	def setUp(self):
		setup_master()
		self.liq = Munisipiu.objects.get(code='LIQ')
		self.postu = PostuAdministrativu.objects.get(code='LIQ-03')
		self.suku = Suku.objects.create(code='LIQ-03-01', name='Vatuvou', postu=self.postu)
		self.inv = make_user(INVESTIGADOR, email='maria@teste.tl', munisipiu_code='LIQ')
		self.admin = make_user(ADMIN)
		self.sa = make_user(SUPERADMIN)

	def form_data(self, aksaun='rai', **extra):
		data = {
			'titulu': 'Eviksaun Maubara', 'data_relatoriu': timezone.localdate().isoformat(),
			'munisipiu': self.liq.pk, 'postu': self.postu.pk, 'suku': self.suku.pk, 'aldeia': '',
			'latitude': '-8.612100', 'longitude': '125.210700', 'gps_akurasia': '12',
			'data_akontesimentu': timezone.localdate().isoformat(),
			'tipu_konflitu': [TipuKonflitu.objects.get(code='GOV-RAI-ESTADU').pk],
			'deskrisaun': 'Familia 15 hetan avizu atu sai.', 'konsentimentu': 'on',
			'nesesidade': [NesesidadeUrjente.objects.get(code='APOIU-LEGAL').pk],
			'aksaun': aksaun,
		}
		for prefix, total in (('afetadu', 1), ('insidente', 1), ('ator', 2)):
			data.update({f'{prefix}-TOTAL_FORMS': total, f'{prefix}-INITIAL_FORMS': 0, f'{prefix}-MIN_NUM_FORMS': 0, f'{prefix}-MAX_NUM_FORMS': 20})
		data.update({'afetadu-0-uma_kain': 15, 'afetadu-0-total_ema': 72, 'afetadu-0-mane': 34, 'afetadu-0-feto': 38})
		data.update({'ator-0-tipu_ator': TipuAtor.objects.get(code='POLISIA').pk, 'ator-0-naran': 'PNTL'})
		data.update(extra)
		return data

	def post(self, url, data=None):
		# Notifikasaun haruka iha transaction.on_commit → tenke ezekuta iha test
		with self.captureOnCommitCallbacks(execute=True):
			return self.client.post(url, data or {})

	def create_kazu(self, aksaun='rai', **extra):
		self.client.force_login(self.inv)
		self.post(reverse('kazu-add'), self.form_data(aksaun, **extra))
		return Kazu.objects.latest('created_at')


class KazuFormTest(KazuBase):
	def test_rai_rascunho(self):
		kazu = self.create_kazu('rai')
		self.assertEqual(kazu.status, 'DRAFT')
		self.assertIsNone(kazu.kode)
		self.assertTrue(kazu.urjente)
		self.assertEqual(kazu.afetadu.get().total_ema, 72)
		self.assertEqual(kazu.ator.count(), 0)          # formuláriu la iha atór ona (troka ho entidade)

	def test_munisipiu_knaar_la_bele_manipula(self):
		dil = Munisipiu.objects.get(code='DIL')
		kazu = self.create_kazu('rai', munisipiu=dil.pk)
		self.assertEqual(kazu.munisipiu, self.liq)

	def test_gps_liu_territoriu_no_akurasia(self):
		self.client.force_login(self.inv)
		r = self.client.post(reverse('kazu-add'), self.form_data(latitude='-6.2', longitude='106.8'))
		self.assertContains(r, 'territóriu Timor-Leste')
		r = self.client.post(reverse('kazu-add'), self.form_data(gps_akurasia='120'))
		self.assertContains(r, '50 m')
		self.assertEqual(Kazu.objects.count(), 0)

	def test_data_akontesimentu_labele_liu_relatoriu(self):
		self.client.force_login(self.inv)
		r = self.client.post(reverse('kazu-add'), self.form_data(data_relatoriu='2026-01-01', data_akontesimentu='2026-02-01'))
		self.assertEqual(r.status_code, 200)
		self.assertEqual(Kazu.objects.count(), 0)

	def test_seluk_presiza_esplika(self):
		self.client.force_login(self.inv)
		r = self.client.post(reverse('kazu-add'), self.form_data(tipu_konflitu=[TipuKonflitu.objects.get(code='SELUK').pk]))
		self.assertContains(r, 'Seluk')
		self.assertEqual(Kazu.objects.count(), 0)

	def test_haruka_la_iha_konsentimentu(self):
		data = self.form_data('haruka')
		del data['konsentimentu']
		self.client.force_login(self.inv)
		self.client.post(reverse('kazu-add'), data)
		self.assertEqual(Kazu.objects.count(), 0)

	def test_mane_feto_tenke_hanesan_total(self):
		self.client.force_login(self.inv)
		self.client.post(reverse('kazu-add'), self.form_data(**{'afetadu-0-feto': 10}))
		self.assertEqual(Kazu.objects.count(), 0)

	def test_dropdown_pola_custom(self):
		self.client.force_login(self.inv)
		r = self.client.get(reverse('kazu-add'))
		self.assertContains(r, 'data-posts-url="/custom/ajax/load-posts/"')
		self.assertContains(r, 'nonce=')


class WorkflowTest(KazuBase):
	def test_fluxu_kompletu_verifika_admin_aprova_superadmin(self):
		kazu = self.create_kazu('haruka')
		self.assertEqual(kazu.status, 'SYNCED')
		self.assertRegex(kazu.kode, r'^RbR-\d{2,}-Liquiçá-')                 # RbR-<n>-<Munisípiu>-<Postu>-<Suku>
		# Notifikasaun + email ba Admin no Superadmin (urjente)
		self.assertEqual(Notification.objects.filter(tipu='KAZU_FOUN').count(), 2)
		self.assertTrue(Notification.objects.filter(recipient=self.admin, is_urgent=True).exists())

		# Investigadór labele edita tan
		r = self.client.get(reverse('kazu-update', args=[kazu.pk]))
		self.assertRedirects(r, reverse('kazu-detail', args=[kazu.pk]))

		# Superadmin labele verifika (nivel 1 ba Admin)
		self.client.force_login(self.sa)
		self.assertEqual(self.post(reverse('kazu-action', args=[kazu.pk, 'verifika'])).status_code, 403)

		# Admin: Verifika
		self.client.force_login(self.admin)
		r = self.client.get(reverse('kazu-detail', args=[kazu.pk]))
		self.assertContains(r, 'data-target="#modal-verifika"')
		self.assertNotContains(r, 'data-target="#modal-aprova"')
		self.post(reverse('kazu-action', args=[kazu.pk, 'verifika']))
		kazu.refresh_from_db()
		self.assertEqual(kazu.status, 'VERIFIED')
		self.assertEqual(kazu.verified_by, self.admin)
		self.assertTrue(Notification.objects.filter(recipient=self.sa, message__contains='aprovasaun').exists())

		# Admin labele aprova
		self.assertEqual(self.post(reverse('kazu-action', args=[kazu.pk, 'aprova'])).status_code, 403)

		# Superadmin: Aprova
		self.client.force_login(self.sa)
		self.post(reverse('kazu-action', args=[kazu.pk, 'aprova']))
		kazu.refresh_from_db()
		self.assertEqual(kazu.status, 'APPROVED')
		self.assertEqual(kazu.approved_by, self.sa)

		# Remata
		self.post(reverse('kazu-action', args=[kazu.pk, 'remata']))
		kazu.refresh_from_db()
		self.assertEqual(kazu.status, 'COMPLETED')
		self.assertEqual(kazu.historia.filter(tipu=KazuHistoria.DADUS).count(), 4)
		self.assertTrue(Notification.objects.filter(recipient=self.inv, tipu='KAZU_STATUS').count() >= 3)

	def test_rejeita_presiza_razaun_depois_hadia_haruka_fali(self):
		kazu = self.create_kazu('haruka')
		kode = kazu.kode
		self.client.force_login(self.admin)
		self.post(reverse('kazu-action', args=[kazu.pk, 'rejeita']), {'nota': ''})
		kazu.refresh_from_db()
		self.assertEqual(kazu.status, 'SYNCED')
		self.post(reverse('kazu-action', args=[kazu.pk, 'rejeita']), {'nota': 'Atór envolvidu la kompletu'})
		kazu.refresh_from_db()
		self.assertEqual(kazu.status, 'REJECTED')
		n = Notification.objects.get(recipient=self.inv, tipu='KAZU_STATUS')
		self.assertIn('Atór envolvidu la kompletu', n.message)
		self.assertTrue(n.is_urgent)

		# Investigadór hadia no haruka fali → kódigu hanesan
		self.client.force_login(self.inv)
		self.assertEqual(self.client.get(reverse('kazu-update', args=[kazu.pk])).status_code, 200)
		self.post(reverse('kazu-submit', args=[kazu.pk]))
		kazu.refresh_from_db()
		self.assertEqual(kazu.status, 'SYNCED')
		self.assertEqual(kazu.kode, kode)

	def test_kansela_final(self):
		kazu = self.create_kazu('haruka')
		self.client.force_login(self.sa)
		self.post(reverse('kazu-action', args=[kazu.pk, 'kansela']), {'nota': 'Duplikadu ho kazu seluk'})
		kazu.refresh_from_db()
		self.assertEqual(kazu.status, 'CANCELED')
		self.post(reverse('kazu-action', args=[kazu.pk, 'verifika']))
		kazu.refresh_from_db()
		self.assertEqual(kazu.status, 'CANCELED')
		self.client.force_login(self.inv)
		self.assertEqual(self.post(reverse('kazu-submit', args=[kazu.pk])).status_code, 302)
		kazu.refresh_from_db()
		self.assertEqual(kazu.status, 'CANCELED')

	def test_butaun_tuir_status(self):
		# Regra butaun: Aprova xave to'o verifika · Rejeita/Kansela xave hafoin verifika ·
		# Rejeitadu: Verifika xave to'o haruka fali · Kanseladu: hotu xave
		from kazu.services import available_actions
		kazu = self.create_kazu('haruka')
		self.assertEqual(available_actions(self.admin, kazu), ['verifika', 'rejeita', 'kansela'])
		self.assertEqual(available_actions(self.sa, kazu), ['rejeita', 'kansela'])     # Aprova xave

		# Superadmin haree Aprova xave ho razaun
		self.client.force_login(self.sa)
		r = self.client.get(reverse('kazu-detail', args=[kazu.pk]))
		self.assertNotContains(r, 'data-target="#modal-aprova"')
		self.assertContains(r, 'Hein Admin verifika uluk')

		# Hafoin verifika: Aprova ativu, Rejeita/Kansela xave (servidór mós bloku)
		self.client.force_login(self.admin)
		self.post(reverse('kazu-action', args=[kazu.pk, 'verifika']))
		kazu.refresh_from_db()
		self.assertEqual(available_actions(self.sa, kazu), ['aprova'])
		self.assertEqual(available_actions(self.admin, kazu), [])
		self.post(reverse('kazu-action', args=[kazu.pk, 'rejeita']), {'nota': 'Koko rejeita hafoin verifika'})
		self.client.force_login(self.sa)
		self.post(reverse('kazu-action', args=[kazu.pk, 'kansela']), {'nota': 'Koko kansela hafoin verifika'})
		kazu.refresh_from_db()
		self.assertEqual(kazu.status, 'VERIFIED')

	def test_rejeitadu_verifika_xave_to_haruka_fali(self):
		from kazu.services import available_actions
		kazu = self.create_kazu('haruka')
		self.client.force_login(self.admin)
		self.post(reverse('kazu-action', args=[kazu.pk, 'rejeita']), {'nota': 'Dadus la kompletu'})
		kazu.refresh_from_db()
		self.assertEqual(available_actions(self.admin, kazu), ['kansela'])
		r = self.client.get(reverse('kazu-detail', args=[kazu.pk]))
		self.assertNotContains(r, 'data-target="#modal-verifika"')
		self.assertContains(r, 'Hein Investigadór hadia no haruka fali')
		self.post(reverse('kazu-action', args=[kazu.pk, 'verifika']))
		kazu.refresh_from_db()
		self.assertEqual(kazu.status, 'REJECTED')

		# Investigadór haruka fali → Verifika loke fali
		self.client.force_login(self.inv)
		self.post(reverse('kazu-submit', args=[kazu.pk]))
		kazu.refresh_from_db()
		self.assertEqual(available_actions(self.admin, kazu), ['verifika', 'rejeita', 'kansela'])

	def test_kanseladu_butaun_hotu_xave(self):
		from kazu.services import action_buttons
		kazu = self.create_kazu('haruka')
		self.client.force_login(self.admin)
		self.post(reverse('kazu-action', args=[kazu.pk, 'kansela']), {'nota': 'Duplikadu ho kazu seluk'})
		kazu.refresh_from_db()
		for user in (self.admin, self.sa):
			self.assertTrue(all(not b['ativu'] for b in action_buttons(user, kazu)))
		r = self.client.get(reverse('kazu-detail', args=[kazu.pk]))
		self.assertNotContains(r, "data-toggle=\"modal\"")
		self.assertContains(r, 'Kazu kanseladu')

	def test_la_publika_iha_formulariu(self):
		kazu = self.create_kazu('rai', la_publika='on')
		self.assertTrue(kazu.la_publika)

	def test_kampu_formulariu_rbr(self):
		# Pergunta husi formuláriu baze dadus sentrál RbR (Airtable)
		kazu = self.create_kazu('rai', tinan_disputa_hahu=2019, projetu='Estrada nasionál', entidade_foti='Ministériu Obras Públikas',
			entidade_kategoria='GOVERNU', enderesu_fatin='Besik merkadu', rai_luan='2.5', rai_luan_unidade='HA',
			iha_dadus_uma_kain='SIN', fonte_dadus_uma_kain='Xefe suku', eviksaun_akontese='SIN', data_eviksaun=timezone.localdate().isoformat(),
			konsultasaun_molok='LAE', notifikasaun_klaru='LAE', uza_forsa='SIN', portavos_naran='Joao', portavos_kontaktu='77001122')
		self.assertEqual((kazu.tinan_disputa_hahu, kazu.entidade_kategoria, str(kazu.rai_luan), kazu.uza_forsa), (2019, 'GOVERNU', '2.50', 'SIN'))
		self.assertEqual(kazu.portavos_naran, 'Joao')
		# Validasaun: tinan futuru no data eviksaun futuru
		from datetime import timedelta
		self.client.force_login(self.inv)
		r = self.client.post(reverse('kazu-add'), self.form_data('rai', tinan_disputa_hahu=timezone.localdate().year + 1,
			data_eviksaun=(timezone.localdate() + timedelta(days=3)).isoformat()))
		self.assertContains(r, 'Tinan la validu')
		self.assertContains(r, 'Data eviksaun labele iha futuru')

	def test_resposta_kondisional_la_rai_kampu_subar(self):
		# Formuláriu badak: tipu la'ós Governu/entidade → Projetu/Entidade hamoos; eviksaun LAE → detalla eviksaun hamoos
		kazu = self.create_kazu('rai', tipu_konflitu=[TipuKonflitu.objects.get(code='KOM-KOM').pk], projetu='Estrada',
			entidade_kategoria='GOVERNU', eviksaun_akontese='LAE', uza_forsa='SIN', observasaun_eviksaun='x',
			iha_dadus_uma_kain='LAE', fonte_dadus_uma_kain='Xefe suku')
		self.assertEqual((kazu.projetu, kazu.uza_forsa, kazu.observasaun_eviksaun, kazu.fonte_dadus_uma_kain), ('', '', '', ''))
		self.assertEqual(kazu.entidade_kategoria, 'GOVERNU')       # entidade ne'ebé foti rai: switch rasik (la depende tipu)
		r = self.client.get(reverse('kazu-update', args=[kazu.pk]))
		self.assertContains(r, 'data-grp="entidade"')
		self.assertContains(r, 'data-switch="portavos"')
		self.assertContains(r, 'data-entidade-ids=')
		self.assertNotContains(r, 'maps-link')

	def test_opsaun_seluk_esplika(self):
		# Entidade "Seluk" → esplika rai; kategoria seluk → esplika hamoos
		kazu = self.create_kazu('rai', entidade_foti='Empreza X', entidade_kategoria='SELUK', entidade_kategoria_seluk='Kooperativa')
		self.assertEqual((kazu.entidade_kategoria, kazu.entidade_kategoria_seluk), ('SELUK', 'Kooperativa'))
		kazu2 = self.create_kazu('rai', entidade_kategoria='GOVERNU', entidade_kategoria_seluk='la relevante')
		self.assertEqual(kazu2.entidade_kategoria_seluk, '')
		r = self.client.get(reverse('kazu-update', args=[kazu.pk]))
		self.assertContains(r, 'data-switch="entidade_foti"')
		self.assertContains(r, 'data-seluk-for="entidade_kategoria"')
		self.assertContains(r, 'data-seluk-for="tribunal_desizaun"')
		self.assertNotContains(r, 'ator-TOTAL_FORMS')

	def test_desizaun_tribunal_seluk(self):
		from kazu.forms import SegimentuKazuForm
		f = SegimentuKazuForm(data={'tribunal_rejistu': 'SIN', 'tribunal_desizaun': 'SELUK', 'tribunal_desizaun_seluk': 'Rekursu'})
		self.assertTrue(f.is_valid(), f.errors)
		self.assertEqual(f.cleaned_data['tribunal_desizaun_seluk'], 'Rekursu')
		f = SegimentuKazuForm(data={'tribunal_rejistu': 'SIN', 'tribunal_desizaun': 'SIN', 'tribunal_desizaun_seluk': 'x'})
		self.assertTrue(f.is_valid())
		self.assertEqual(f.cleaned_data['tribunal_desizaun_seluk'], '')

	def test_kodigu_la_bentrok(self):
		k1 = self.create_kazu('haruka')
		k2 = self.create_kazu('haruka')
		self.assertNotEqual(k1.kode, k2.kode)
		self.assertTrue(k1.kode.startswith('RbR-01-') and k2.kode.startswith('RbR-02-'))

	def test_desizaun_rbr_ofisial_legal(self):
		# Desizaun RbR troka Status Kazu: kazu tenke verifika uluk; rejista iha istória
		kazu = self.create_kazu('haruka')
		legal = make_user(OFISIAL_LEGAL)
		self.client.force_login(legal)
		self.post(reverse('kazu-status-kazu', args=[kazu.pk]), {'desizaun_rbr': 'ADVOKASIA'})
		kazu = Kazu.objects.get(pk=kazu.pk)
		self.assertEqual(kazu.desizaun, '')                  # seidauk verifika
		self.client.force_login(self.admin)
		self.post(reverse('kazu-action', args=[kazu.pk, 'verifika']))
		self.client.force_login(legal)
		self.post(reverse('kazu-status-kazu', args=[kazu.pk]), {'desizaun_rbr': 'ADVOKASIA', 'nota': 'Tribunál Distritál'})
		kazu = Kazu.objects.get(pk=kazu.pk)
		self.assertEqual((kazu.desizaun, kazu.get_desizaun_display()), ('ADVOKASIA', 'Advokasia ativu'))
		self.assertTrue(kazu.historia.filter(status_foun='ADVOKASIA', nota='Tribunál Distritál').exists())
		r = self.client.get(reverse('kazu-detail', args=[kazu.pk]))
		self.assertContains(r, 'name="desizaun_rbr"')
		self.assertContains(r, 'RbR refere ona ba advogadu privadu')
		self.assertNotContains(r, 'name="status_kazu"')


class AccessTest(KazuBase):
	def test_investigador_seluk_labele_haree(self):
		kazu = self.create_kazu('rai')
		outro = make_user(INVESTIGADOR, email='joao@teste.tl')
		self.client.force_login(outro)
		self.assertEqual(self.client.get(reverse('kazu-detail', args=[kazu.pk])).status_code, 404)
		self.assertEqual(self.client.get(reverse('kazu-update', args=[kazu.pk])).status_code, 403)
		self.assertNotContains(self.client.get(reverse('kazu-list')), str(kazu))

	def test_analista_haree_maibe_labele_aksaun(self):
		kazu = self.create_kazu('haruka')
		self.client.force_login(make_user(ANALISTA))
		r = self.client.get(reverse('kazu-detail', args=[kazu.pk]))
		self.assertEqual(r.status_code, 200)
		self.assertNotContains(r, "data-toggle=\"modal\"")
		self.assertEqual(self.post(reverse('kazu-action', args=[kazu.pk, 'verifika'])).status_code, 403)

	def test_admin_labele_kria_kazu(self):
		self.client.force_login(self.admin)
		self.assertEqual(self.client.get(reverse('kazu-add')).status_code, 403)

	def test_aksaun_tenke_post(self):
		kazu = self.create_kazu('haruka')
		self.client.force_login(self.admin)
		self.assertEqual(self.client.get(reverse('kazu-action', args=[kazu.pk, 'verifika'])).status_code, 405)


class EvidensiaTest(KazuBase):
	def test_foto_kompresa_limite_no_media_protegidu(self):
		kazu = self.create_kazu('rai')
		url = reverse('kazu-evidensia', args=[kazu.pk])
		for i in range(5):
			r = self.client.post(url, {'tipu': 'FOTO', 'file': SimpleUploadedFile(f'f{i}.jpg', jpg_bytes(), 'image/jpeg')})
			self.assertEqual(r.status_code, 302)
		self.assertEqual(kazu.foto_count(), 5)
		foto = kazu.evidensia.first()
		with Image.open(foto.file.path) as img:
			self.assertLessEqual(max(img.size), 1600)
		kazu.refresh_from_db()
		self.assertEqual(kazu.status, 'ONGOING')        # GPS + foto → Iha Terrenu
		r = self.client.post(url, {'tipu': 'FOTO', 'file': SimpleUploadedFile('f6.jpg', jpg_bytes(), 'image/jpeg')})
		self.assertContains(r, 'máximu 5')

		# Media: dono bele loke; investigadór seluk labele; la login → login
		self.assertEqual(self.client.get(foto.file.url).status_code, 200)
		self.client.force_login(make_user(INVESTIGADOR, email='joao@teste.tl'))
		self.assertEqual(self.client.get(foto.file.url).status_code, 404)
		self.client.logout()
		self.assertEqual(self.client.get(foto.file.url).status_code, 302)

	def test_foto_galeria_barak_dala_ida(self):
		# Galeria: hili foto barak iha upload ida; limite 5 kada kazu
		kazu = self.create_kazu('rai')
		url = reverse('kazu-evidensia', args=[kazu.pk])
		foto = lambda n: [SimpleUploadedFile(f'g{i}.jpg', jpg_bytes(), 'image/jpeg') for i in range(n)]
		r = self.client.post(url, {'tipu': 'FOTO', 'file': foto(3), 'deskrisaun': 'Uma estraga'})
		self.assertEqual(r.status_code, 302)
		self.assertEqual(kazu.foto_count(), 3)
		self.assertEqual(kazu.evidensia.filter(deskrisaun='Uma estraga').count(), 3)
		# Restu 2: hili 3 → rejeita hotu (la tama ida)
		r = self.client.post(url, {'tipu': 'FOTO', 'file': foto(3)})
		self.assertContains(r, '2 tan deit')
		self.assertEqual(kazu.foto_count(), 3)
		# Vídeo / dokumentu: file ida deit
		pdf = [SimpleUploadedFile(f'd{i}.pdf', b'%PDF-1.4 teste', 'application/pdf') for i in range(2)]
		r = self.client.post(url, {'tipu': 'DOKUMENTU', 'file': pdf})
		self.assertContains(r, 'file ida deit')
		self.assertContains(self.client.get(url), 'data-fonte="galeria"')

	def test_detalla_la_erru_ho_evidensia_sein_file(self):
		kazu = self.create_kazu('rai')
		Evidensia.objects.create(kazu=kazu, tipu='VIDEO', file='')
		self.assertEqual(self.client.get(reverse('kazu-detail', args=[kazu.pk])).status_code, 200)
		self.assertEqual(self.client.get(reverse('kazu-evidensia', args=[kazu.pk])).status_code, 200)

	def test_formatu_la_permite(self):
		kazu = self.create_kazu('rai')
		r = self.client.post(reverse('kazu-evidensia', args=[kazu.pk]), {'tipu': 'VIDEO', 'file': SimpleUploadedFile('x.exe', b'MZ', 'application/octet-stream')})
		self.assertContains(r, 'Formatu')
		self.assertEqual(Evidensia.objects.count(), 0)


class KomanduTesteOnlineTest(KazuBase):
	def test_cek_kazu_hatudu_dalan_kazu(self):
		from io import StringIO
		from django.core.management import call_command
		kazu = self.create_kazu('haruka')
		self.client.force_login(self.admin)
		self.post(reverse('kazu-action', args=[kazu.pk, 'verifika']))
		self.client.force_login(self.sa)
		self.post(reverse('kazu-action', args=[kazu.pk, 'aprova']))
		kazu.refresh_from_db()
		out = StringIO()
		call_command('cek_kazu', '--kode', kazu.kode, stdout=out)
		linha = [l for l in out.getvalue().splitlines() if kazu.kode in l][0]
		self.assertIn('WEB', linha)
		self.assertIn('APPROVED', linha)
		self.assertTrue(linha.rstrip().endswith('SIN'))              # mosu iha portal

	@override_settings(DEBUG=False)
	def test_teste_online_labele_iha_production(self):
		from django.core.management import call_command
		from django.core.management.base import CommandError
		with self.assertRaises(CommandError):
			call_command('teste_online')

	@override_settings(DEBUG=True)
	def test_teste_online_kria_konta_tolu(self):
		from io import StringIO
		from django.core.management import call_command
		call_command('teste_online', stdout=StringIO())
		for email in ('teste.investigador@redebarai.org', 'teste.admin@redebarai.org', 'teste.superadmin@redebarai.org'):
			from django.contrib.auth.models import User
			u = User.objects.get(username=email)
			self.assertTrue(u.check_password('Teste#Online-2026') and not u.pesoaluser.must_change_password, email)


class ImportExcelTest(KazuBase):
	# Import kazu husi Excel (Admin deit) + hadia lokasaun iha mapa
	def excel(self, lina, naran='kazu.xlsx'):
		from io import BytesIO
		from openpyxl import Workbook
		from django.core.files.uploadedfile import SimpleUploadedFile
		from kazu.importa import NARAN_KOLUN
		wb = Workbook()
		ws = wb.active
		ws.title = 'Kazu'
		ws.append(NARAN_KOLUN)
		for d in lina:
			ws.append([d.get(k, '') for k in NARAN_KOLUN])
		buf = BytesIO()
		wb.save(buf)
		return SimpleUploadedFile(naran, buf.getvalue())

	def lina(self, **extra):
		d = {'data_relatoriu': timezone.localdate().isoformat(), 'munisipiu': 'LIQ', 'tipu_konflitu': 'GOV-RAI-ESTADU',
			'deskrisaun': 'Familia hetan avizu atu sai.', 'konsentimentu': 'SIN', 'uma_kain': 4, 'mane': 6, 'feto': 7}
		d.update(extra)
		return d

	def upload(self, lina):
		self.client.force_login(self.admin)
		r = self.client.post(reverse('kazu-import'), {'file': self.excel(lina)})
		self.assertEqual(r.status_code, 302, r.content[:300])
		from kazu.models import KazuImport
		return KazuImport.objects.latest('created_at')

	def test_admin_deit(self):
		for user, kodigu in ((self.inv, 403), (self.sa, 403), (self.admin, 200)):
			self.client.force_login(user)
			self.assertEqual(self.client.get(reverse('kazu-import')).status_code, kodigu)
		r = self.client.get(reverse('kazu-import-template'))
		self.assertEqual(r.status_code, 200)
		self.assertTrue(r.content.startswith(b'PK'))

	def test_pratinjau_konfirma_no_gps_aproksimadu(self):
		imp = self.upload([
			self.lina(latitude='-8.612100', longitude='125.210700', postu='LIQ-03', suku='LIQ-03-01'),   # GPS loos
			self.lina(deskrisaun='La iha GPS'),                                                         # sentru munisípiu
			self.lina(deskrisaun='GPS la kompletu', latitude='-8.6'),                                    # la kompletu
			self.lina(deskrisaun='GPS li\'ur TL', latitude='-6.2', longitude='106.8'),                    # Jakarta
			self.lina(munisipiu='XYZ'),                                                                  # erru
			self.lina(tipu_konflitu='', deskrisaun=''),                                                  # erru
		])
		self.assertEqual((imp.total, imp.total_ok, imp.total_aproksimadu), (6, 4, 3))
		self.assertEqual(Kazu.objects.count(), 0)                     # pratinjau: seidauk kria
		r = self.client.get(reverse('kazu-import-detail', args=[imp.pk]))
		self.assertContains(r, 'XYZ')
		self.assertContains(r, 'data-target="#modal-konfirma-import"')

		self.post(reverse('kazu-import-konfirma', args=[imp.pk]))
		kazu = Kazu.objects.filter(importasaun=imp)
		self.assertEqual(kazu.count(), 4)
		self.assertTrue(all(k.status == 'SYNCED' and k.kode.startswith('RbR-') and '-Liquiçá' in k.kode for k in kazu))
		self.assertEqual(kazu.filter(gps_aproksimadu=True).count(), 3)
		loos = kazu.get(gps_aproksimadu=False)
		self.assertEqual(str(loos.latitude), '-8.612100')
		self.assertEqual(loos.afetadu.get().total_ema, 13)
		self.assertTrue(loos.historia.filter(nota__contains='Import Excel').exists())
		self.assertTrue(Notification.objects.filter(recipient=self.sa, message__contains='Excel').exists())
		# Konfirma dala rua: la kria tan
		self.post(reverse('kazu-import-konfirma', args=[imp.pk]))
		self.assertEqual(Kazu.objects.count(), 4)

	def test_kolun_formulariu_rbr_no_segimentu(self):
		# Dadus tuan husi Airtable: label Tetun ka kódigu; kampu segimentu kria KazuSegimentu
		from kazu.models import KazuSegimentu
		imp = self.upload([
			self.lina(tinan_disputa_hahu=2017, eviksaun_akontese='Sin', uza_forsa='la hatene', entidade_kategoria='Kompañia Nasionál',
				rai_luan='3,5', rai_luan_unidade='HA', katuas_ferik=2, status_rezolusaun='Seidauk resolve', desizaun_rbr='advokasia ativu',
				tribunal_rejistu='Sin', tribunal_data='2025-03-10', fokal_naran='Ana'),
			self.lina(deskrisaun='Opsaun sala', eviksaun_akontese='Talvez'),
		])
		self.assertEqual((imp.total, imp.total_ok), (2, 1))
		self.assertTrue(any('Talvez' in e for e in imp.dadus[1]['erru']))
		self.post(reverse('kazu-import-konfirma', args=[imp.pk]))
		k = Kazu.objects.get(importasaun=imp)
		self.assertEqual((k.tinan_disputa_hahu, k.eviksaun_akontese, k.uza_forsa, k.entidade_kategoria, str(k.rai_luan), k.rai_luan_unidade),
			(2017, 'SIN', 'LAHATENE', 'KOMPANIA_NASIONAL', '3.50', 'HA'))
		self.assertEqual(k.afetadu.get().katuas_ferik, 2)
		seg = KazuSegimentu.objects.get(kazu=k)
		self.assertEqual((seg.status_rezolusaun, seg.desizaun_rbr, seg.tribunal_rejistu, str(seg.tribunal_data), seg.fokal_naran),
			('SEIDAUK', 'ADVOKASIA', 'SIN', '2025-03-10', 'Ana'))

	def test_la_iha_konsentimentu_la_tama_portal(self):
		imp = self.upload([self.lina(konsentimentu='')])
		self.post(reverse('kazu-import-konfirma', args=[imp.pk]))
		self.assertFalse(Kazu.objects.get().konsentimentu)

	def test_file_la_validu(self):
		from django.core.files.uploadedfile import SimpleUploadedFile
		self.client.force_login(self.admin)
		r = self.client.post(reverse('kazu-import'), {'file': SimpleUploadedFile('kazu.xlsx', b'naran,data\n1,2')})
		self.assertEqual(r.status_code, 200)
		self.assertContains(r, '.xlsx')

	def test_hadia_lokasaun(self):
		imp = self.upload([self.lina()])
		self.post(reverse('kazu-import-konfirma', args=[imp.pk]))
		kazu = Kazu.objects.get()
		self.assertTrue(kazu.gps_aproksimadu)
		url = reverse('kazu-lokasaun', args=[kazu.pk])
		self.assertContains(self.client.get(reverse('kazu-detail', args=[kazu.pk])), url)
		self.assertContains(self.client.get(url), 'mapa-pick')
		# Li'ur Timor-Leste: rejeita
		self.post(url, {'latitude': '-6.200000', 'longitude': '106.800000'})
		kazu.refresh_from_db()
		self.assertTrue(kazu.gps_aproksimadu)
		# Fatin loos
		self.post(url, {'latitude': '-8.598765', 'longitude': '125.256789'})
		kazu.refresh_from_db()
		self.assertFalse(kazu.gps_aproksimadu)
		self.assertEqual(str(kazu.longitude), '125.256789')
		self.assertTrue(kazu.historia.filter(nota__contains='Lokasaun muda').exists())
		# Investigadór labele; hafoin aprova labele muda
		self.client.force_login(self.inv)
		self.assertEqual(self.client.get(url).status_code, 403)
		Kazu.objects.filter(pk=kazu.pk).update(status='APPROVED')
		self.client.force_login(self.admin)
		self.assertRedirects(self.client.get(url), reverse('kazu-detail', args=[kazu.pk]))


class SegimentuTest(KazuBase):
	# Segimentu kazu (eskritóriu RbR): tribunál, notifikasaun, status rezolusaun, akompañamentu
	def test_papel_no_rai(self):
		from kazu.models import KazuSegimentu
		kazu = self.create_kazu('haruka')
		url = reverse('kazu-segimentu', args=[kazu.pk])
		for user, kodigu in ((self.inv, 403), (make_user(ANALISTA), 403), (make_user(OFISIAL_LEGAL), 200), (self.sa, 200), (self.admin, 200)):
			self.client.force_login(user)
			self.assertEqual(self.client.get(url).status_code, kodigu)
		# Kada seksaun rai ketak (butaun + modal iha detalla) → fila ba kartaun Segimentu
		detalla = reverse('kazu-detail', args=[kazu.pk]) + '#segimentu'
		r = self.post(url, {'seksaun': 'status', 'next': 'detalla', 'status-status_rezolusaun': 'SEIDAUK', 'status-desizaun_rbr': 'ADVOKASIA'})
		self.assertRedirects(r, detalla, fetch_redirect_response=False)
		self.post(url, {'seksaun': 'tribunal', 'next': 'detalla', 'tribunal-tribunal_rejistu': 'DADAUN', 'tribunal-tribunal_data': '2026-08-01'})
		self.post(url, {'seksaun': 'notifikasaun', 'next': 'detalla', 'notifikasaun-notif_simu': 'SIN', 'notifikasaun-notif_husi': 'Ministériu Justisa'})
		seg = KazuSegimentu.objects.get(kazu=kazu)
		self.assertEqual((seg.status_rezolusaun, seg.desizaun_rbr, seg.tribunal_rejistu, seg.updated_by), ('SEIDAUK', 'ADVOKASIA', 'DADAUN', self.admin))
		self.assertEqual(seg.fokal_naran, self.inv.pesoaluser.pesoal.name)         # Fokal point otomátiku la lakon
		self.assertTrue(kazu.historia.filter(nota__startswith='Segimentu').exists())
		r = self.client.get(reverse('kazu-detail', args=[kazu.pk]))
		self.assertContains(r, 'Ministériu Justisa')
		self.assertContains(r, 'Advokasia ativu')

	def test_akompanamentu(self):
		kazu = self.create_kazu('haruka')
		self.client.force_login(self.admin)
		url = reverse('kazu-akompanamentu', args=[kazu.pk])
		self.post(url, {'data': timezone.localdate().isoformat(), 'asaun': 'Vizita komunidade no reuniaun ho xefe suku'})
		self.assertEqual(kazu.akompanamentu.count(), 1)
		self.assertContains(self.client.get(reverse('kazu-detail', args=[kazu.pk])), 'Vizita komunidade')
		self.client.force_login(self.inv)
		self.assertEqual(self.post(url, {'data': timezone.localdate().isoformat(), 'asaun': 'x'}).status_code, 403)


def _bidang(*pontu):
	anel = [list(p) for p in pontu] + [list(pontu[0])]
	return {'type': 'Feature', 'properties': {}, 'geometry': {'type': 'Polygon', 'coordinates': [anel]}}


BIDANG_A = _bidang((125.5600, -8.5560), (125.5612, -8.5561), (125.5615, -8.5572), (125.5603, -8.5575))
BIDANG_B = _bidang((125.5610, -8.5565), (125.5620, -8.5565), (125.5620, -8.5570), (125.5610, -8.5570))


class PoligonTest(KazuBase):
	def fc(self, *features):
		return {'type': 'FeatureCollection', 'features': list(features)}

	def rai(self, kazu, data):
		import json
		return self.client.post(reverse('kazu-poligon', args=[kazu.pk]), json.dumps({'poligon': data}), content_type='application/json')

	def test_kalkula_hanesan_turf(self):
		# Valór referénsia husi Turf.js 7.2 (turf.area / turf.length / turf.union)
		from kazu.poligon import kalkula
		fc, luan, keliling = kalkula(self.fc(BIDANG_A, BIDANG_B))
		self.assertAlmostEqual(fc['features'][0]['properties']['luan_m2'], 19440.48, places=1)
		self.assertAlmostEqual(fc['features'][0]['properties']['keliling_m'], 565.22, places=1)
		self.assertAlmostEqual(fc['features'][1]['properties']['luan_m2'], 6113.36, places=1)
		self.assertAlmostEqual(luan, 23247.44, places=1)          # uniaun: sobrepoin la konta dala rua
		self.assertGreater(fc['features'][0]['properties']['naruk_m'], fc['features'][0]['properties']['lebar_m'])

	def test_validasaun(self):
		from django.core.exceptions import ValidationError
		from kazu.poligon import valida
		with self.assertRaisesMessage(ValidationError, 'Timor-Leste'):
			valida(self.fc(_bidang((10, 10), (10.001, 10), (10.001, 10.001))))
		with self.assertRaisesMessage(ValidationError, 'kruza'):            # liña kruza (forma 8)
			valida(self.fc(_bidang((125.56, -8.556), (125.561, -8.557), (125.561, -8.556), (125.56, -8.557))))
		with self.assertRaisesMessage(ValidationError, 'pontu 3'):
			valida({'type': 'Polygon', 'coordinates': [[[125.56, -8.556], [125.561, -8.556], [125.56, -8.556]]]})

	def test_investigador_rai_no_rai_luan_otomatiku(self):
		kazu = self.create_kazu('rai')
		r = self.rai(kazu, self.fc(BIDANG_A))
		self.assertEqual(r.status_code, 200)
		kazu.refresh_from_db()
		self.assertEqual((str(kazu.rai_luan), kazu.rai_luan_unidade), ('1.94', 'HA'))
		self.assertEqual(str(kazu.poligon_luan_m2), '19440.48')
		self.assertTrue(kazu.historia.filter(nota__startswith='Poligon rai: 1 área').exists())
		# Formuláriu: Rai nia luan xavi (husi poligon)
		form = self.client.get(reverse('kazu-update', args=[kazu.pk])).context['form']
		self.assertTrue(form.fields['rai_luan'].disabled)
		# Hamoos poligon
		self.assertEqual(self.rai(kazu, None).status_code, 200)
		kazu.refresh_from_db()
		self.assertIsNone(kazu.poligon)

	def test_permisaun(self):
		kazu = self.create_kazu('haruka')                          # haruka ona → Investigadór la bele edita
		self.assertEqual(self.rai(kazu, self.fc(BIDANG_A)).status_code, 403)
		self.client.force_login(make_user(ANALISTA, email='an@teste.tl'))
		self.assertEqual(self.rai(kazu, self.fc(BIDANG_A)).status_code, 403)
		self.client.force_login(self.admin)
		self.assertEqual(self.rai(kazu, self.fc(BIDANG_A, BIDANG_B)).status_code, 200)
		r = self.client.get(reverse('kazu-detail', args=[kazu.pk]))
		self.assertContains(r, 'leaflet-geoman.min.js')
		self.assertContains(r, 'id="poligon-dadus"')
		Kazu.objects.filter(pk=kazu.pk).update(status='CANCELED')
		self.assertEqual(self.rai(kazu, self.fc(BIDANG_A)).status_code, 403)
		outro = make_user(INVESTIGADOR, email='outro@teste.tl')
		self.client.force_login(outro)
		self.assertEqual(self.rai(kazu, self.fc(BIDANG_A)).status_code, 404)

	def test_poligon_la_validu_la_rai(self):
		kazu = self.create_kazu('rai')
		r = self.rai(kazu, self.fc(_bidang((125.56, -8.556), (125.561, -8.557), (125.561, -8.556), (125.56, -8.557))))
		self.assertEqual(r.status_code, 400)
		self.assertIn('kruza', r.json()['erru'])
		kazu.refresh_from_db()
		self.assertIsNone(kazu.poligon)


class FollowupTest(KazuBase):
	# Fokal point otomátiku + Follow-up: kazu loke fali ba Investigadór → haruka fali → Verifika → Aprova
	def verifika(self, kazu):
		self.client.force_login(self.admin)
		self.post(reverse('kazu-action', args=[kazu.pk, 'verifika']))
		kazu.refresh_from_db()
		return kazu

	def test_fokal_point_otomatiku(self):
		kazu = self.create_kazu('rai')
		seg = kazu.segimentu
		self.assertEqual((seg.fokal_naran, seg.fokal_organizasaun, seg.fokal_tipu), ('Investigador Teste', 'Rede ba Rai', 'SEKRETARIADU'))

	def test_followup_fluxu(self):
		from kazu.models import FOLLOWUP, SYNCED
		kazu = self.verifika(self.create_kazu('haruka'))
		foun = make_user(INVESTIGADOR, email='joao@teste.tl')
		url = reverse('kazu-followup', args=[kazu.pk])
		# Investigadór labele; investigadór husi munisípiu seluk labele simu
		self.client.force_login(self.inv)
		self.assertEqual(self.post(url, {'investigador': foun.pk, 'nota': 'Survei fali'}).status_code, 403)
		self.client.force_login(self.admin)
		r = self.client.get(reverse('kazu-detail', args=[kazu.pk]))
		self.assertContains(r, 'id="modal-followup"')
		self.assertContains(r, 'name="investigador"')
		self.post(url, {'investigador': foun.pk, 'nota': 'Foti foto foun no sukat poligon'})
		kazu.refresh_from_db()
		self.assertEqual((kazu.status, kazu.followup_ba), (FOLLOWUP, foun))
		self.assertEqual(kazu.segimentu.fokal_naran, 'Investigador Teste')
		self.assertTrue(foun.notifications.filter(message__contains='Follow-up').exists())
		# Investigadór follow-up bele haree, edita no haruka fali
		self.client.force_login(foun)
		self.assertEqual(self.client.get(reverse('kazu-update', args=[kazu.pk])).status_code, 200)
		self.post(reverse('kazu-submit', args=[kazu.pk]))
		kazu.refresh_from_db()
		self.assertEqual(kazu.status, SYNCED)
		self.assertTrue(kazu.historia.filter(nota='Haruka fali hafoin follow-up').exists())
		# Verifika fali
		self.assertEqual(self.verifika(kazu).status, 'VERIFIED')

	def test_followup_validasaun(self):
		kazu = self.create_kazu('haruka')                # Hein verifikasaun → seidauk bele follow-up
		self.client.force_login(self.admin)
		self.post(reverse('kazu-followup', args=[kazu.pk]), {'investigador': self.inv.pk, 'nota': 'Survei fali'})
		kazu.refresh_from_db()
		self.assertEqual(kazu.status, 'SYNCED')
		kazu = self.verifika(kazu)
		seluk = make_user(INVESTIGADOR, email='bobo@teste.tl', munisipiu_code='BOB')
		self.post(reverse('kazu-followup', args=[kazu.pk]), {'investigador': seluk.pk, 'nota': 'Survei fali'})
		kazu.refresh_from_db()
		self.assertEqual(kazu.status, 'VERIFIED')        # munisípiu seluk → rejeita


class ObservasaunTipuTest(KazuBase):
	def test_observasaun_tipu_kazu_opsional(self):
		# "Observasaun kona-ba tipu kazu" (uluk Deskrisaun Insidente): bele haruka mamuk
		kazu = self.create_kazu('haruka', deskrisaun='')
		self.assertEqual(kazu.status, 'SYNCED')
		r = self.client.get(reverse('kazu-add'))
		self.assertContains(r, 'Fo esplikasaun badak kona ba tipu kazu, se karik presiza.')
		self.assertContains(r, 'Observasaun kona-ba tipu kazu')


class AirtableImportTest(KazuBase):
	# Import CSV / Excel ho kabesallu baze dadus sentrál RbR (Airtable "Kazu Hotu") + export → import fali
	def csv(self, lina):
		import csv
		import io
		from django.core.files.uploadedfile import SimpleUploadedFile
		from kazu.airtable import KABESALLU
		buf = io.StringIO()
		w = csv.writer(buf)
		w.writerow(KABESALLU)
		for d in lina:
			w.writerow([d.get(h, '') for h in KABESALLU])
		return SimpleUploadedFile('Baze_Central-Kazu_Hotu_.csv', buf.getvalue().encode('utf-8-sig'), 'text/csv')

	def upload(self, f):
		from kazu.models import KazuImport
		self.client.force_login(self.admin)
		r = self.client.post(reverse('kazu-import'), {'file': f})
		self.assertEqual(r.status_code, 302, r.content[:300])
		return KazuImport.objects.latest('created_at')

	LINA = {
		'Identifikasaun kazu': 'RBR/7_2015_Vatuvou', 'Kazu nia numero': '7', 'Numero Referensia Kazu (auto)': 'RBR/7',
		'Tinan Kazu Hahu': '2015', 'Data Simu Kazu iha RBR': '22/9/2016', 'Tinan Simu Kazu iha RBR': '2016',
		'Kazu': 'Vatuvou', 'Tipu Kazu': 'Governu hasai komunidade husi rai abandonadu ou rai estatutu la klaru', 'Verified': 'checked',
		'Entidade Benefisiariu': 'Governu,Kompanhia Nasional', 'Munisipiu': 'Liquica', 'Suku': 'Vatuvou ',
		'Rai nia Luan (Metru ka Hektar)': '17.000 M2', 'Rai nia luan (ha)': '0.0', 'Dadus Uma Kain iha ka lae?': 'Iha',
		'Uma Kain afetadu hira': '12', 'Feto ': '28', 'Mane': '30', 'Total Ema': '58',
		'Naran fokal point RBR nian': 'Domingos', 'Tipu Fokal Point': 'Sekretariadu RBR', 'Rejistu iha tribunal?': 'Agora dadaun registu hela iha tribunal ',
		'Data rejistu iha tribunal': '10/16/09', 'Simu Notifikasaun Ona?': 'Lahatene', 'Eviksaun Akontese ona?': 'Sin', 'Data Eviksaun': 'La hatene',
		'Status Kazu': 'Claim balu resolve balu seidauk', "RBR nia desizaun ba Kazu ne'e": 'Advokasia Ativu',
		'Pontu Kordenadu (GPS)': 'https://maps.app.goo.gl/abc', 'Formatu update kazu': 'https://airtable.com/x', 'Created By': 'Tahan Airtable',
	}

	def test_import_airtable_csv(self):
		from kazu.importa import konfirma
		imp = self.upload(self.csv([self.LINA, {'Numero Referensia Kazu (auto)': 'RBR/8', 'Kazu nia numero': '8', 'Rai nia luan (ha)': '0.0'}]))
		self.assertEqual((imp.total, imp.total_ok), (1, 1))                 # liña mamuk (ID automátiku de'it) la tama
		self.assertEqual(konfirma(imp, self.admin), 1)
		k = Kazu.objects.get(referensia_rbr='RBR/7')
		self.assertEqual((k.status, k.verified_by, k.titulu, k.kode), ('VERIFIED', self.admin, 'Vatuvou', 'RBR/7_2015_Vatuvou'))   # ID husi Excel
		self.assertEqual((str(k.data_relatoriu), k.tinan_disputa_hahu, k.suku, k.gps_aproksimadu), ('2016-09-22', 2015, self.suku, True))
		self.assertEqual(list(k.tipu_konflitu.values_list('code', flat=True)), ['GOV-RAI-ABANDONADU'])
		self.assertEqual((str(k.rai_luan), k.rai_luan_unidade, k.entidade_kategoria, k.iha_dadus_uma_kain, k.eviksaun_akontese), ('17000.00', 'M2', 'GOVERNU', 'SIN', 'SIN'))
		af = k.afetadu.get()
		self.assertEqual((af.uma_kain, af.total_ema, af.mane, af.feto), (12, 58, 30, 28))
		s = k.segimentu
		self.assertEqual((s.fokal_tipu, s.tribunal_rejistu, str(s.tribunal_data), s.notif_simu, s.status_rezolusaun, s.desizaun_rbr),
			('SEKRETARIADU', 'DADAUN', '2009-10-16', 'LAHATENE', 'BALU_RESOLVE', 'ADVOKASIA'))
		self.assertIn('La hatene', k.observasaun_eviksaun)               # data la klaru → observasaun
		self.assertIn('maps.app.goo.gl', k.observasaun)
		# Import fali → referénsia iha ona (la duplika)
		imp2 = self.upload(self.csv([self.LINA]))
		self.assertEqual(imp2.total_ok, 0)
		self.assertIn('RBR/7', ' '.join(imp2.dadus[0]['erru']))

	def test_export_import_fali(self):
		# Export SIBAR (kolun Airtable) → import iha sistema seluk: dadus hanesan
		import io
		from openpyxl import load_workbook
		from django.core.files.uploadedfile import SimpleUploadedFile
		from kazu.importa import lee_excel, valida
		k = self.create_kazu('haruka', rai_luan='2.5', rai_luan_unidade='HA', eviksaun_akontese='SIN')
		self.client.force_login(self.admin)
		self.post(reverse('kazu-action', args=[k.pk, 'verifika']))
		xlsx = self.client.get(reverse('report-export-excel')).content
		ws = load_workbook(io.BytesIO(xlsx)).active
		self.assertEqual(ws['A1'].value, 'Identifikasaun kazu')
		Kazu.objects.all().update(referensia_rbr=None, kode=None)      # sistema seluk: ID seidauk iha
		_n, _s, lina = lee_excel(SimpleUploadedFile('export.xlsx', xlsx))
		r = valida(lina)[0]
		self.assertTrue(r['ok'], r['erru'])
		d = r['dadus']
		self.assertEqual((d['munisipiu'], d['tipu_konflitu'], d['latitude'], d['verifikadu']), (self.liq.pk, list(k.tipu_konflitu.values_list('pk', flat=True)), '-8.612100', True))
		from decimal import Decimal
		self.assertEqual((Decimal(d['rbr']['rai_luan']), d['rbr']['rai_luan_unidade'], d['rbr']['eviksaun_akontese']), (Decimal('2.5'), 'HA', 'SIN'))


class FormulariuDocxTest(KazuBase):
	# Pergunta tuir orden dokumentu "Perguntas husi Baze de Dadus Central nian"
	def test_orden_no_label_dokumentu(self):
		self.client.force_login(self.inv)
		html = self.client.get(reverse('kazu-add')).content.decode()
		orden = ['Numeru kazu', 'Data Simu Kazu iha RbR', 'Tinan Simu Kazu iha RbR', 'Tinan Kazu Hahu', 'Tipu Kazu',
			'Observasaun kona-ba tipu kazu', 'Munisipiu', 'Pontu Kordenadu (GPS)', 'Enderesu ka Deskrisaun Fatin',
			'Dadus Uma Kain iha ka lae?', 'Fontes Dadus Uma Kain', 'Organizasaun seluk ne&#x27;ebé halo akompaniamentu',
			'Rejistu iha tribunal?', 'Notifikasaun husi se?', 'Eviksaun Akontese ona?', 'Data ikus cek status kazu',
			'RBR nia desizaun ba Kazu ne&#x27;e', 'Molok eviksaun iha konsultasaun ka lae?', 'Akompanamentu ba Kazu']
		pos = [html.find(t) for t in orden]
		self.assertTrue(all(p > 0 for p in pos), [t for t, p in zip(orden, pos) if p < 0])
		self.assertEqual(pos, sorted(pos))

	def test_numeru_tinan_segimentu_no_akompanamentu(self):
		kazu = self.create_kazu('rai', numeru_rbr='42', **{'seg-tribunal_rejistu': 'SIN', 'seg-status_rezolusaun': 'SEIDAUK',
			'seg-org_seluk': 'HAK'}, akompanamentu_foun='Vizita komunidade')
		kazu.refresh_from_db()
		self.assertEqual((kazu.referensia_rbr, kazu.tinan_simu), ('RBR/42', timezone.localdate().year))
		self.assertEqual((kazu.segimentu.tribunal_rejistu, kazu.segimentu.status_rezolusaun, kazu.segimentu.org_seluk), ('SIN', 'SEIDAUK', 'HAK'))
		self.assertEqual(kazu.segimentu.fokal_naran, 'Investigador Teste')          # fokal point automátiku la lakon
		self.assertEqual(kazu.akompanamentu.get().asaun, 'Vizita komunidade')
		# Numeru duplikadu → erru
		r = self.client.post(reverse('kazu-add'), self.form_data('rai', numeru_rbr='42'))
		self.assertContains(r, 'RBR/42 iha sistema ona')
		# Data la hatene: tinan de'it
		k2 = self.create_kazu('rai', data_relatoriu='', tinan_simu='2015', numeru_rbr='43')
		self.assertEqual((k2.data_relatoriu, k2.tinan_simu), (None, 2015))

	def test_resposta_kondisional_segimentu(self):
		# Rejistu tribunál = Lae → detalla tribunál la rai; Simu notifikasaun = Lae → detalla notifikasaun la rai; tipu la'ós Seluk → esplika la rai
		kazu = self.create_kazu('rai', tipu_seluk='la presiza', **{'seg-tribunal_rejistu': 'LAE', 'seg-tribunal_representa': 'Advogadu',
			'seg-notif_simu': 'LAE', 'seg-notif_husi': 'Ministériu', 'seg-tribunal_desizaun': 'SIN'})
		s = kazu.segimentu
		self.assertEqual((s.tribunal_representa, s.tribunal_desizaun, s.notif_husi, kazu.tipu_seluk), ('', '', '', ''))
		html = self.client.get(reverse('kazu-update', args=[kazu.pk])).content.decode()
		for g in ('rai', 'seluk', 'org', 'tribunal', 'tribunal_desizaun', 'notif', 'status'):
			self.assertIn(f'data-grp="{g}"', html)


class SeksaunOneToOneTest(TestCase):
	# Kampu seksaun (tabela OneToOne) lee / hakerek iha Kazu direta
	def setUp(self):
		setup_master()
		self.inv = make_user(INVESTIGADOR)

	def test_rai_no_lee_seksaun(self):
		from kazu.models import KazuEviksaun, KazuFatin, KazuPortavos
		k = Kazu.objects.create(munisipiu=Munisipiu.objects.get(code='LIQ'), created_by=self.inv,
			eviksaun_akontese='SIN', uza_forsa='LAE', portavos_naran='Joao', rai_luan='12.50')
		self.assertEqual(KazuEviksaun.objects.get(kazu=k).eviksaun_akontese, 'SIN')
		self.assertEqual(KazuPortavos.objects.get(kazu=k).portavos_naran, 'Joao')
		k = Kazu.objects.get(pk=k.pk)
		self.assertEqual((k.eviksaun_akontese, k.get_uza_forsa_display(), str(k.rai_luan)), ('SIN', 'Lae', '12.50'))
		self.assertFalse(KazuFatin.objects.filter(kazu=k, enderesu_fatin='x').exists())
		self.assertEqual(Kazu.objects.filter(eviksaun__eviksaun_akontese='SIN').count(), 1)
		# update_fields ho kampu seksaun
		k.enderesu_fatin = 'Fatin foun'
		k.save(update_fields=['enderesu_fatin', 'updated_at'])
		self.assertEqual(KazuFatin.objects.get(kazu=k).enderesu_fatin, 'Fatin foun')
		# Kazu la iha seksaun → valór default, la iha erru
		k2 = Kazu.objects.create(munisipiu=Munisipiu.objects.get(code='LIQ'), created_by=self.inv)
		self.assertEqual((k2.eviksaun_akontese, k2.rai_luan_unidade), ('', 'M2'))
		self.assertFalse(KazuEviksaun.objects.filter(kazu=k2).exists())

	def test_hapus_kazu_hapus_seksaun(self):
		from kazu.models import KazuEviksaun
		k = Kazu.objects.create(munisipiu=Munisipiu.objects.get(code='LIQ'), created_by=self.inv, eviksaun_akontese='SIN')
		k.delete()
		self.assertFalse(KazuEviksaun.objects.exists())


class PortalKonsentimentuTest(KazuBase):
	# Konsentimentu iha import + Admin hili kazu ne'ebé mosu iha portal públiku
	csv, upload, LINA = AirtableImportTest.csv, AirtableImportTest.upload, AirtableImportTest.LINA
	def test_kolun_konsentimentu_iha_template_no_csv(self):
		from kazu.airtable import KABESALLU, H_KONSENTIMENTU, H_LA_PUBLIKA
		self.assertIn(H_KONSENTIMENTU, KABESALLU)
		self.assertIn(H_LA_PUBLIKA, KABESALLU)
		imp = self.upload(self.csv([{**self.LINA, H_KONSENTIMENTU: 'Sin', H_LA_PUBLIKA: 'Lae'}]))
		d = imp.dadus[0]['dadus']
		self.assertEqual((d['konsentimentu'], d['la_publika']), (True, False))

	def test_admin_marka_portal_iha_pratinjau(self):
		ref2 = {**self.LINA, 'Numero Referensia Kazu (auto)': 'RBR/9', 'Identifikasaun kazu': 'RBR/9_x'}
		imp = self.upload(self.csv([self.LINA, ref2]))          # laiha kolun konsentimentu → LAE
		self.assertTrue(all(not r['dadus']['konsentimentu'] for r in imp.dadus))
		lina1 = imp.dadus[0]['lina']
		with self.captureOnCommitCallbacks(execute=True):
			self.client.post(reverse('kazu-import-konfirma', args=[imp.pk]),
				{'pilih_portal': '1', 'konsentimentu': [lina1], 'portal': [lina1, imp.dadus[1]['lina']]})
		k1, k2 = Kazu.objects.get(referensia_rbr='RBR/7'), Kazu.objects.get(referensia_rbr='RBR/9')
		self.assertEqual((k1.konsentimentu, k1.la_publika), (True, False))
		self.assertEqual((k2.konsentimentu, k2.la_publika), (False, False))  # portal la depende ba konsentimentu

	def test_import_laiha_konsentimentu_mosu_iha_portal(self):
		# hanesan input manuál: kazu import mosu iha portal, exetu "La publika = Sin"
		from kazu.importa import konfirma
		ref2 = {**self.LINA, 'Numero Referensia Kazu (auto)': 'RBR/9', 'Identifikasaun kazu': 'RBR/9_x', 'La publika iha portal': 'Sin'}
		imp = self.upload(self.csv([self.LINA, ref2]))
		konfirma(imp, self.admin)
		self.assertFalse(Kazu.objects.get(referensia_rbr='RBR/7').la_publika)
		self.assertTrue(Kazu.objects.get(referensia_rbr='RBR/9').la_publika)

	def test_hadia_portal_import_tuan(self):
		from io import StringIO
		from django.core.management import call_command
		from kazu.importa import konfirma
		ref2 = {**self.LINA, 'Numero Referensia Kazu (auto)': 'RBR/9', 'Identifikasaun kazu': 'RBR/9_x', 'La publika iha portal': 'Sin'}
		imp = self.upload(self.csv([self.LINA, ref2]))
		konfirma(imp, self.admin)
		Kazu.objects.update(la_publika=True)                     # simula regra tuan (laiha konsentimentu → subar)
		call_command('hadia_portal_import', stdout=StringIO())
		self.assertTrue(Kazu.objects.get(referensia_rbr='RBR/7').la_publika)      # haree de'it
		call_command('hadia_portal_import', aplika=True, stdout=StringIO())
		self.assertFalse(Kazu.objects.get(referensia_rbr='RBR/7').la_publika)
		self.assertTrue(Kazu.objects.get(referensia_rbr='RBR/9').la_publika)      # Excel "La publika = Sin"

	def test_hafoin_import_hatudu_no_subar(self):
		from kazu.importa import konfirma
		from publiku.services import portal_queryset
		imp = self.upload(self.csv([self.LINA]))
		konfirma(imp, self.admin)
		k = Kazu.objects.get(referensia_rbr='RBR/7')
		Kazu.objects.filter(pk=k.pk).update(status='APPROVED')
		self.client.post(reverse('kazu-import-portal', args=[imp.pk]), {'asaun': 'hatudu', 'kazu': [k.pk]})
		self.assertTrue(portal_queryset().filter(pk=k.pk).exists())
		self.client.post(reverse('kazu-import-portal', args=[imp.pk]), {'asaun': 'subar', 'kazu': [k.pk]})
		self.assertFalse(portal_queryset().filter(pk=k.pk).exists())

	def test_detalla_admin_muda_portal_investigador_labele(self):
		k = self.create_kazu('haruka')
		Kazu.objects.filter(pk=k.pk).update(status='APPROVED', konsentimentu=False)
		self.client.force_login(self.inv)
		self.client.post(reverse('kazu-portal', args=[k.pk]), {'konsentimentu': '1', 'publika': '1'})
		k.refresh_from_db()
		self.assertFalse(k.konsentimentu)
		self.client.force_login(self.sa)
		r = self.client.get(reverse('kazu-detail', args=[k.pk]))
		self.assertContains(r, 'form-portal-kazu')
		self.client.post(reverse('kazu-portal', args=[k.pk]), {'konsentimentu': '1', 'publika': '1'})
		k.refresh_from_db()
		self.assertTrue(k.iha_portal)
		self.assertTrue(k.historia.filter(nota__icontains='Portal').exists())


class MigrasaunDesizaunTest(KazuBase):
	# Status Kazu tuan → Desizaun RbR (migrasaun 0016): la troka desizaun ne'ebé iha ona
	def test_mapa_status_kazu(self):
		import importlib
		from django.apps import apps
		from kazu.models import KazuSegimentu
		mig = importlib.import_module('kazu.migrations.0016_desizaun_husi_status_kazu')
		k1, k2, k3 = (self.create_kazu('haruka') for _i in range(3))
		Kazu.objects.filter(pk=k1.pk).update(status_kazu='AKSAUN_LEGAL')
		Kazu.objects.filter(pk=k2.pk).update(status_kazu='TAKA')
		Kazu.objects.filter(pk=k3.pk).update(status_kazu='ABERTU')
		KazuSegimentu.objects.filter(kazu__in=[k1, k2, k3]).update(desizaun_rbr='')
		KazuSegimentu.objects.update_or_create(kazu=k3, defaults={'desizaun_rbr': 'ADVOKASIA'})     # iha ona → la muda
		mig.ba_desizaun(apps, None)
		d = {k: Kazu.objects.get(pk=k.pk).desizaun for k in (k1, k2, k3)}
		self.assertEqual((d[k1], d[k2], d[k3]), ('ADVOKASIA', 'ARKIVU', 'ADVOKASIA'))


class SekretariaduMapaGpsTest(KazuBase):
	# Sekretariadu online: fatin hili iha mapa (la iha akurasia GPS) → rai no manda ba server
	def test_fatin_husi_mapa_manda_ba_server(self):
		from config.rbac import SEKRETARIADU
		sek = make_user(SEKRETARIADU, email='sek@teste.tl', munisipiu_code='XXX')
		self.client.force_login(sek)
		r = self.client.get(reverse('kazu-add'))
		self.assertTrue(r.context['gps_mapa'])
		self.assertContains(r, 'gps_hili.js')
		self.post(reverse('kazu-add'), self.form_data('haruka', gps_akurasia=''))
		kazu = Kazu.objects.latest('created_at')
		self.assertEqual((kazu.status, kazu.munisipiu, kazu.gps_akurasia), ('SYNCED', self.liq, None))

	def test_investigador_gps_automatiku(self):
		self.client.force_login(self.inv)
		r = self.client.get(reverse('kazu-add'))
		self.assertFalse(r.context['gps_mapa'])
		self.assertNotContains(r, 'gps_hili.js')


class ImportIdExcelTest(AirtableImportTest):
	# ID Kazu tuir "Identifikasaun kazu" husi Excel: obrigatóriu, la repete, la muda
	def test_id_mamuk_no_repete(self):
		lina_mamuk = dict(self.LINA, **{'Identifikasaun kazu': '', 'Numero Referensia Kazu (auto)': 'RBR/31'})
		lina_rep = dict(self.LINA, **{'Numero Referensia Kazu (auto)': 'RBR/32'})
		imp = self.upload(self.csv([self.LINA, lina_mamuk, lina_rep]))
		erru = [' '.join(r['erru']) for r in imp.dadus]
		self.assertEqual(erru[0], '')
		self.assertIn('mamuk', erru[1])
		self.assertIn('RBR/7_2015_Vatuvou', erru[2])          # ID repete iha file

	def test_id_la_bele_muda_iha_formulariu(self):
		from kazu.forms import KazuForm
		self.assertNotIn('kode', KazuForm().fields)


class KodeFormatuTest(TestCase):
	# ID Kazu: RbR-<númeru global>-<Munisípiu>-<Postu>-<Suku>-<Aldeia>; RBR/n (pasta) uza n
	def setUp(self):
		setup_master()
		self.inv = make_user(INVESTIGADOR)
		self.liq = Munisipiu.objects.get(code='LIQ')
		self.postu = PostuAdministrativu.objects.get(code='LIQ-03')
		self.suku = Suku.objects.create(code='LIQ-03-09', name='Vatuvou', postu=self.postu)

	def kazu(self, **extra):
		from kazu.services import generate_kode
		from django.db import transaction
		k = Kazu.objects.create(munisipiu=self.liq, postu=self.postu, suku=self.suku, created_by=self.inv, **extra)
		with transaction.atomic():
			k.kode = generate_kode(k)
		k.save()
		return k

	def test_formatu_no_kontador(self):
		a, b = self.kazu(), self.kazu()
		self.assertEqual(a.kode, f'RbR-01-Liquiçá-{self.postu.name}-Vatuvou')
		self.assertTrue(b.kode.startswith('RbR-02-'))

	def test_numeru_pasta_rbr(self):
		k = self.kazu(referensia_rbr='RBR/153')
		self.assertTrue(k.kode.startswith('RbR-153-Liquiçá-'))
		self.assertTrue(self.kazu().kode.startswith('RbR-154-'))      # kontador kontinua husi 153


class IdKazuHakerekTest(KazuBase):
	# ID Kazu hakerek direta husi Airtable iha formuláriu: tama hanesan, haruka la muda, depois la bele edita
	def test_id_husi_airtable(self):
		k = self.create_kazu('haruka', id_kazu='RBR/166_2023_Bidau Santana')
		self.assertEqual((k.kode, k.referensia_rbr, k.status), ('RBR/166_2023_Bidau Santana', 'RBR/166', 'SYNCED'))

	def test_id_la_bele_muda_no_la_repete(self):
		from kazu.forms import KazuForm
		k = self.create_kazu('rai', id_kazu='RBR/155__')
		f = KazuForm(instance=k, munisipiu_knaar=[self.liq])
		self.assertTrue(f.fields['id_kazu'].disabled)
		self.client.post(reverse('kazu-add'), self.form_data('rai', id_kazu='RBR/155__'))
		self.assertEqual(Kazu.objects.filter(kode='RBR/155__').count(), 1)     # duplikadu la tama

	def test_mamuk_id_automatiku(self):
		k = self.create_kazu('haruka')
		self.assertTrue(k.kode.startswith('RbR-'))


class IdSujestaunTest(KazuBase):
	# ID hakerek iha ona → mensajen ho ID / númeru livre
	def test_sujestaun(self):
		from kazu.kode import sujere_id
		self.create_kazu('rai', id_kazu='RBR/155__')
		r = self.client.post(reverse('kazu-add'), self.form_data('rai', id_kazu='RBR/155__'))
		self.assertContains(r, 'RBR/156__')
		self.assertEqual(sujere_id('RBR/155__'), ('RBR/156__', 156))
		j = self.client.get(reverse('kazu-id-livre'), {'id': 'RBR/155__'}).json()
		self.assertEqual((j['livre'], j['sujere'], j['numeru']), (False, 'RBR/156__', 156))
		self.assertTrue(self.client.get(reverse('kazu-id-livre'), {'id': 'RBR/999_X'}).json()['livre'])

	def test_id_hanesan_iha_segundu_hanesan_la_erru_500(self):
		# ema rua hakerek ID hanesan: validasaun pasa ba ema rua, database bloku ida → mensajen, la'ós 500
		from unittest import mock
		from django.db import IntegrityError
		self.client.force_login(self.inv)
		with mock.patch('kazu.views.kazu_v._save_kazu', side_effect=IntegrityError('duplicate key')):
			r = self.client.post(reverse('kazu-add'), self.form_data('rai', id_kazu='RBR/321_X'))
		self.assertEqual(r.status_code, 200)
		self.assertContains(r, 'ema seluk')
		self.assertFalse(Kazu.objects.filter(kode='RBR/321_X').exists())

	def test_id_ikus_no_kontinua_formatu_foun(self):
		from kazu.kode import sujere_id
		self.create_kazu('rai', id_kazu='RbR-40-Dili-Dom Aleixo-Fatuhada-05')
		j = self.client.get(reverse('kazu-id-livre'), {'id': ''}).json()          # formuláriu loke: hatudu ID ikus
		self.assertEqual((j['ikus_numeru'], j['ikus_id'], j['tuir_mai']), (40, 'RbR-40-Dili-Dom Aleixo-Fatuhada-05', 41))
		self.assertEqual(sujere_id('RbR-40-Dili-Dom Aleixo-Fatuhada-05'), ('RbR-41-Dili-Dom Aleixo-Fatuhada-05', 41))
		r = self.client.post(reverse('kazu-add'), self.form_data('rai', id_kazu='RbR-40-Dili-Dom Aleixo-Fatuhada-05'))
		self.assertContains(r, 'RbR-41-Dili-Dom Aleixo-Fatuhada-05')
		self.assertContains(r, 'númeru 40')
