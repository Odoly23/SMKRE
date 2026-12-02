from datetime import timedelta
from django.conf import settings
from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from config.rbac import ADMIN, SUPERADMIN, INVESTIGADOR, ANALISTA
from config.testing import setup_master, make_user, PASSWORD
from users.models import Pesoal, PesoalUser, OfflinePermission
from users.tasks import check_offline_permission
from users.validators import NotDefaultPasswordValidator


class LoginTest(TestCase):
	def setUp(self):
		cache.clear()                 # limite login kada IP rai iha cache
		setup_master()
		self.user = make_user(ADMIN, email='joana@teste.tl')

	def test_login_ho_email_la_haree_letra_boot(self):
		r = self.client.post(reverse('login'), {'username': 'JOANA@teste.tl', 'password': PASSWORD})
		self.assertEqual(r.status_code, 302)
		self.assertTrue(r['Location'].startswith(reverse('home') + '?_tab='))   # ID tab foun

	def test_login_sala_hatudu_erru(self):
		r = self.client.post(reverse('login'), {'username': 'joana@teste.tl', 'password': 'sala'})
		self.assertEqual(r.status_code, 200)
		self.assertFalse(r.wsgi_request.user.is_authenticated)

	@override_settings(AXES_FAILURE_LIMIT=3)
	def test_konta_xave_hafoin_sala_barak(self):
		for _ in range(3):
			self.client.post(reverse('login'), {'username': 'joana@teste.tl', 'password': 'sala'})
		r = self.client.post(reverse('login'), {'username': 'joana@teste.tl', 'password': PASSWORD})
		self.assertEqual(r.status_code, 429)

	def test_pajina_login_redirect_se_login_ona(self):
		self.client.force_login(self.user)
		self.assertRedirects(self.client.get(reverse('login')), reverse('home'))


class LoginSubarTest(TestCase):
	# login iha /Tama-Lai/ de'it; URL ne'e la sai iha pájina públiku ka redirect
	def setUp(self):
		cache.clear()
		setup_master()

	def test_url_login(self):
		self.assertEqual(reverse('login'), '/Tama-Lai/')
		r = self.client.get('/Tama-Lai/')
		self.assertEqual(r.status_code, 200)
		self.assertEqual(r['X-Robots-Tag'], 'noindex, nofollow')
		self.assertRedirects(self.client.get('/tama-lai/'), '/Tama-Lai/')
		self.assertEqual(self.client.get('/login/').status_code, 404)

	def test_pajina_privadu_la_fo_sai_url_login(self):
		r = self.client.get('/kazu/')
		self.assertEqual(r.status_code, 302)
		self.assertTrue(r['Location'].startswith(reverse('portal')))
		self.assertNotIn('Tama-Lai', r['Location'])


class LoginSeguransaTest(TestCase):
	def setUp(self):
		cache.clear()
		setup_master()
		self.user = make_user(ADMIN, email='joana@teste.tl')

	def post(self, username, password, **extra):
		return self.client.post(reverse('login'), dict({'username': username, 'password': password}, **extra))

	def test_sql_injection_la_tama(self):
		payloads = ["' OR '1'='1", "joana@teste.tl' --", "joana@teste.tl'; DROP TABLE auth_user; --",
			"' UNION SELECT username, password FROM auth_user --", "admin'/*@teste.tl", "x@y.tl\x00"]
		for p in payloads:
			for u, pw in ((p, p), ('joana@teste.tl', p), (p, PASSWORD)):
				r = self.post(u, pw)
				self.assertIn(r.status_code, (200, 429), p)          # 429 = axes / limite IP xave ona
				self.assertFalse(r.wsgi_request.user.is_authenticated, p)
		self.assertTrue(User.objects.filter(username='joana@teste.tl').exists())      # tabela la lakon

	def test_honeypot_bloku_robot(self):
		r = self.post('joana@teste.tl', PASSWORD, website='http://spam.example')
		self.assertEqual(r.status_code, 200)
		self.assertFalse(r.wsgi_request.user.is_authenticated)

	def test_password_naruk_liu_rejeita(self):
		r = self.post('joana@teste.tl', 'a' * 5000)
		self.assertEqual(r.status_code, 200)
		self.assertFalse(r.wsgi_request.user.is_authenticated)

	@override_settings(AXES_FAILURE_LIMIT=1000)
	def test_limite_kada_ip(self):
		from users.views.account_v import LOGIN_IP_LIMITE
		for i in range(LOGIN_IP_LIMITE):
			self.post(f'ema{i}@teste.tl', 'sala')
		r = self.post('joana@teste.tl', PASSWORD)
		self.assertEqual(r.status_code, 429)
		self.assertFalse(r.wsgi_request.user.is_authenticated)

	def test_erru_jeral_la_fo_sai_email(self):
		a = self.post('joana@teste.tl', 'sala').context['form'].non_field_errors()
		b = self.post('la-iha@teste.tl', 'sala').context['form'].non_field_errors()
		self.assertEqual(list(a), list(b))

	def test_log_la_bele_injeta_liña(self):
		from users.views.account_v import _log_seguru
		self.assertNotIn('\n', _log_seguru('a@b.tl\nLogin: admin IP 1.2.3.4'))


class ForceChangePasswordTest(TestCase):
	def test_redirect_lori_id_tab_la_loop(self):
		# login → /?_tab=X → troka password tenke lori _tab (tab_sesaun.js) — la'ós loop login ↔ troka password
		from config.rbac import ANALISTA
		self.client.logout()                          # setUp login ona ho utilizador seluk
		u = make_user(ANALISTA, email='ana@teste.tl', must_change=True)
		r = self.client.post(reverse('login'), {'username': u.username, 'password': PASSWORD, 'website': ''})
		r = self.client.get(r['Location'])
		self.assertEqual(r.status_code, 302)
		self.assertIn(reverse('user-change-password') + '?_tab=', r['Location'])
		self.assertEqual(self.client.get(reverse('login') + '?tab=1').status_code, 200)     # tab foun bele hatama password

	def setUp(self):
		setup_master()
		self.user = make_user(INVESTIGADOR, must_change=True, password=settings.DEFAULT_PASSWORD)
		self.client.force_login(self.user)

	def test_tenke_troka_password_uluk(self):
		self.assertRedirects(self.client.get(reverse('home')), reverse('user-change-password'))

	def test_troka_password_libera_asesu(self):
		r = self.client.post(reverse('user-change-password'), {
			'old_password': settings.DEFAULT_PASSWORD, 'new_password1': 'Lafaek#Terrenu-77', 'new_password2': 'Lafaek#Terrenu-77'})
		self.assertRedirects(r, reverse('user-change-password-done'))
		self.assertFalse(PesoalUser.objects.get(user=self.user).must_change_password)
		self.assertEqual(self.client.get(reverse('home')).status_code, 200)

	def test_labele_uza_password_default_fali(self):
		r = self.client.post(reverse('user-change-password'), {
			'old_password': settings.DEFAULT_PASSWORD, 'new_password1': settings.DEFAULT_PASSWORD, 'new_password2': settings.DEFAULT_PASSWORD})
		self.assertEqual(r.status_code, 200)
		self.assertTrue(PesoalUser.objects.get(user=self.user).must_change_password)


class RBACTest(TestCase):
	def setUp(self):
		setup_master()

	def test_investigador_no_analista_labele_jere_utilizador(self):
		for role in (INVESTIGADOR, ANALISTA):
			self.client.force_login(make_user(role))
			self.assertEqual(self.client.get(reverse('pesoal-list')).status_code, 403)

	def test_investigador_hatene_link_maibe_labele_asesu_utilizador(self):
		# hatene link (URL) la sufisiente: pájina jestaun utilizador hotu 403, dadus la muda
		alvo = make_user(ADMIN, email='alvo@teste.tl')
		p = alvo.pesoaluser.pesoal
		self.client.force_login(make_user(INVESTIGADOR))
		urls = [reverse('pesoal-list'), reverse('pesoal-add'), reverse('offline-list'), reverse('offline-give'),
			reverse('hamoos', args=['utilizador', p.uuid])] + \
			[reverse(n, args=[p.uuid]) for n in ('pesoal-detail', 'pesoal-update', 'user-reset-password', 'user-activate', 'user-taka-sesaun')]
		for url in urls:
			self.assertEqual(self.client.get(url).status_code, 403, url)
			self.assertEqual(self.client.post(url, {'konfirma': '1', 'name': 'Hack'}).status_code, 403, url)
		p.refresh_from_db(); alvo.refresh_from_db()
		self.assertTrue(alvo.is_active)
		self.assertNotEqual(p.name, 'Hack')
		self.assertEqual(self.client.get(reverse('user-account')).status_code, 200)   # nia konta rasik: OK

	def test_utilizador_la_iha_group_la_500(self):
		u = User.objects.create_user(username='sein@teste.tl', password=PASSWORD)
		self.client.force_login(u)
		self.assertEqual(self.client.get(reverse('pesoal-list')).status_code, 403)

	def test_admin_labele_edita_superadmin(self):
		sa = make_user(SUPERADMIN)
		self.client.force_login(make_user(ADMIN))
		pk = sa.pesoaluser.pesoal.uuid
		self.assertEqual(self.client.get(reverse('pesoal-update', args=[pk])).status_code, 403)
		self.assertEqual(self.client.post(reverse('user-reset-password', args=[pk])).status_code, 403)

	def test_admin_labele_kria_superadmin(self):
		self.client.force_login(make_user(ADMIN))
		r = self.client.post(reverse('pesoal-add'), {'name': 'X', 'sexo': 'Mane', 'email': 'x@teste.tl', 'role': SUPERADMIN})
		self.assertEqual(r.status_code, 200)
		self.assertFalse(User.objects.filter(username='x@teste.tl').exists())


class PesoalTest(TestCase):
	def setUp(self):
		setup_master()
		self.admin = make_user(ADMIN)
		self.client.force_login(self.admin)

	def _add(self, **extra):
		data = {'name': 'Maria Soares', 'sexo': 'Feto', 'email': 'Maria@Teste.tl', 'phone': '77001122',
			'role': INVESTIGADOR, 'munisipiu': self.admin.pesoaluser.pesoal.munisipiu_id}
		data.update(extra)
		return self.client.post(reverse('pesoal-add'), data)

	def test_aumenta_kria_user_group_no_email(self):
		with self.captureOnCommitCallbacks(execute=True):
			r = self._add()
		p = Pesoal.objects.get(email='maria@teste.tl')
		self.assertRedirects(r, reverse('pesoal-detail', args=[p.uuid]))
		u = p.pesoaluser.user
		self.assertEqual(u.username, 'maria@teste.tl')
		self.assertTrue(u.check_password(settings.DEFAULT_PASSWORD))
		self.assertTrue(u.groups.filter(name=INVESTIGADOR).exists())
		self.assertTrue(p.pesoaluser.must_change_password)
		self.assertTrue(u.password.startswith('argon2'))
		self.assertEqual(len(mail.outbox), 1)
		self.assertIn('maria@teste.tl', mail.outbox[0].to)

	def test_investigador_tenke_iha_munisipiu(self):
		r = self._add(munisipiu='')
		self.assertEqual(r.status_code, 200)
		self.assertFalse(Pesoal.objects.filter(email='maria@teste.tl').exists())

	def test_email_labele_duplikadu(self):
		self._add()
		r = self._add(name='Seluk')
		self.assertEqual(r.status_code, 200)
		self.assertEqual(Pesoal.objects.filter(email='maria@teste.tl').count(), 1)

	def test_reset_password(self):
		u = make_user(INVESTIGADOR)
		r = self.client.post(reverse('user-reset-password', args=[u.pesoaluser.pesoal.uuid]))
		self.assertEqual(r.status_code, 302)
		u.refresh_from_db()
		self.assertTrue(u.check_password(settings.DEFAULT_PASSWORD))
		self.assertTrue(PesoalUser.objects.get(user=u).must_change_password)
		self.assertEqual(len(mail.outbox), 1)

	def test_reset_tenke_post(self):
		u = make_user(INVESTIGADOR)
		self.assertEqual(self.client.get(reverse('user-reset-password', args=[u.pesoaluser.pesoal.uuid])).status_code, 405)

	def test_hapara_utilizador_kansela_offline(self):
		u = make_user(INVESTIGADOR)
		OfflinePermission.objects.create(user=u, given_by=self.admin)
		self.client.post(reverse('user-activate', args=[u.pesoaluser.pesoal.uuid]))
		u.refresh_from_db()
		self.assertFalse(u.is_active)
		self.assertFalse(OfflinePermission.objects.valid().filter(user=u).exists())

	def test_labele_hapara_an_rasik(self):
		r = self.client.post(reverse('user-activate', args=[self.admin.pesoaluser.pesoal.uuid]))
		self.assertEqual(r.status_code, 403)


class OfflinePermissionTest(TestCase):
	def setUp(self):
		setup_master()
		self.admin = make_user(ADMIN)
		self.inv = make_user(INVESTIGADOR)

	def test_admin_fo_autorizasaun_loron_7(self):
		self.client.force_login(self.admin)
		self.client.post(reverse('offline-give'), {'user': self.inv.pk})
		perm = OfflinePermission.objects.valid().get(user=self.inv)
		self.assertAlmostEqual((perm.end_date - perm.start_date).days, 7)
		self.assertEqual(len(mail.outbox), 1)

	def test_superadmin_bele_fo(self):
		self.client.force_login(make_user(SUPERADMIN))
		self.assertEqual(self.client.post(reverse('offline-give'), {'user': self.inv.pk}).status_code, 302)
		self.assertTrue(OfflinePermission.objects.filter(user=self.inv, is_active=True).exists())

	def test_renova_troka_antigu(self):
		p1 = OfflinePermission.objects.create(user=self.inv, given_by=self.admin)
		self.client.force_login(self.admin)
		self.client.post(reverse('offline-renew', args=[p1.pk]))
		self.assertEqual(OfflinePermission.objects.filter(user=self.inv, is_active=True).count(), 1)

	def test_task_hamate_remata(self):
		OfflinePermission.objects.create(user=self.inv, given_by=self.admin,
			start_date=timezone.now() - timedelta(days=8), end_date=timezone.now() - timedelta(days=1))
		result = check_offline_permission()
		self.assertEqual(result['expired'], 1)
		self.assertFalse(OfflinePermission.objects.filter(user=self.inv, is_active=True).exists())


class JWTTest(TestCase):
	def setUp(self):
		setup_master()
		self.admin = make_user(ADMIN)
		self.inv = make_user(INVESTIGADOR)
		self.url = reverse('api-token')

	def test_la_iha_autorizasaun_la_hetan_token(self):
		r = self.client.post(self.url, {'username': self.inv.username, 'password': PASSWORD})
		self.assertEqual(r.status_code, 400)

	def test_admin_la_hetan_token_sinkron(self):
		r = self.client.post(self.url, {'username': self.admin.username, 'password': PASSWORD})
		self.assertEqual(r.status_code, 400)

	def test_ho_autorizasaun_hetan_token_no_refresh(self):
		OfflinePermission.objects.create(user=self.inv, given_by=self.admin)
		r = self.client.post(self.url, {'username': self.inv.username.upper(), 'password': PASSWORD})
		self.assertEqual(r.status_code, 200)
		self.assertIn('offline_until', r.json())
		me = self.client.get(reverse('api-me'), HTTP_AUTHORIZATION='Bearer ' + r.json()['access'])
		self.assertEqual(me.json()['role'], INVESTIGADOR)
		ok = self.client.post(reverse('api-token-refresh'), {'refresh': r.json()['refresh']})
		self.assertEqual(ok.status_code, 200)

	def test_autorizasaun_remata_hetan_token_ba_sinkron_deit(self):
		from datetime import timedelta
		from django.utils import timezone
		agora = timezone.now()
		OfflinePermission.objects.create(user=self.inv, given_by=self.admin, start_date=agora - timedelta(days=9), end_date=agora - timedelta(days=2))
		r = self.client.post(self.url, {'username': self.inv.username, 'password': PASSWORD})
		self.assertEqual(r.status_code, 200)
		self.assertFalse(r.json()['offline_ativu'])            # app labele kria kazu foun
		self.assertIsNone(r.json()['offline_until'])

	def test_kansela_autorizasaun_hapara_refresh(self):
		OfflinePermission.objects.create(user=self.inv, given_by=self.admin)
		r = self.client.post(self.url, {'username': self.inv.username, 'password': PASSWORD})
		from users.services import cancel_offline
		cancel_offline(self.inv, by=self.admin)
		bad = self.client.post(reverse('api-token-refresh'), {'refresh': r.json()['refresh']})
		self.assertIn(bad.status_code, (400, 401))


class PasswordResetEmailTest(TestCase):
	def setUp(self):
		setup_master()
		self.user = make_user(INVESTIGADOR, email='ana@teste.tl')

	def test_haluha_password_haruka_email(self):
		r = self.client.post(reverse('password_reset'), {'email': 'ana@teste.tl'})
		self.assertRedirects(r, reverse('password_reset_done'))
		self.assertEqual(len(mail.outbox), 1)
		self.assertIn('/utilizador/password-reset/', mail.outbox[0].body)

	def test_email_la_rejista_la_hatudu_erru(self):
		r = self.client.post(reverse('password_reset'), {'email': 'la-iha@teste.tl'})
		self.assertRedirects(r, reverse('password_reset_done'))
		self.assertEqual(len(mail.outbox), 0)


class ValidatorLianTest(TestCase):
	def test_password_default_la_valida(self):
		with self.assertRaises(ValidationError):
			NotDefaultPasswordValidator().validate(settings.DEFAULT_PASSWORD)

	def test_troka_lian_rai_iha_konta(self):
		setup_master()
		u = make_user(ANALISTA)
		self.client.force_login(u)
		r = self.client.post(reverse('set-language'), {'language': 'pt', 'next': '/'})
		self.assertEqual(r.cookies[settings.LANGUAGE_COOKIE_NAME].value, 'pt')
		self.assertEqual(Pesoal.objects.get(pesoaluser__user=u).lian, 'pt')

	def test_next_externu_la_permite(self):
		r = self.client.post(reverse('set-language'), {'language': 'en', 'next': 'https://evil.example/'})
		self.assertEqual(r['Location'], '/')


class PinOfflineTest(TestCase):
	# PIN app offline husi Admin: rai hash, haruka email, verifika iha login dahuluk app
	def setUp(self):
		setup_master()
		self.admin = make_user(ADMIN)
		self.inv = make_user(INVESTIGADOR, must_change=True)
		self.url = reverse('api-token')

	def _fo(self, pin=''):
		self.client.force_login(self.admin)
		return self.client.post(reverse('offline-give'), {'user': self.inv.pk, 'pin': pin})

	def test_admin_fo_pin_no_email_iha_username_password_pin(self):
		self._fo('482915')
		pu = PesoalUser.objects.get(user=self.inv)
		self.assertTrue(pu.pin_offline and '482915' not in pu.pin_offline)     # hash deit
		body = mail.outbox[-1].alternatives[0][0] if mail.outbox[-1].alternatives else mail.outbox[-1].body
		for testu in (self.inv.username, settings.DEFAULT_PASSWORD, '482915'):
			self.assertIn(testu, body)

	def test_pin_mamuk_sistema_kria(self):
		self._fo('')
		self.assertTrue(PesoalUser.objects.get(user=self.inv).pin_offline)

	def test_pin_fasil_rejeita(self):
		r = self._fo('123456')
		self.assertEqual(r.status_code, 200)
		self.assertFalse(OfflinePermission.objects.filter(user=self.inv).exists())

	def test_password_troka_ona_la_haruka_password_default(self):
		PesoalUser.objects.filter(user=self.inv).update(must_change_password=False)
		self._fo('482915')
		body = mail.outbox[-1].alternatives[0][0] if mail.outbox[-1].alternatives else mail.outbox[-1].body
		self.assertNotIn(settings.DEFAULT_PASSWORD, body)

	def test_login_app_setup_presiza_pin_loos(self):
		self._fo('482915')
		base = {'username': self.inv.username, 'password': PASSWORD, 'setup': True}
		self.assertEqual(self.client.post(self.url, base).status_code, 400)                       # la iha PIN
		self.assertEqual(self.client.post(self.url, {**base, 'pin': '000111'}).status_code, 400)  # PIN sala
		r = self.client.post(self.url, {**base, 'pin': '482915'})
		self.assertEqual(r.status_code, 200)
		self.assertTrue(r.json()['pin_admin'])
		# Relogin (sesaun remata, HP iha ona PIN) → la presiza PIN
		self.assertEqual(self.client.post(self.url, {'username': self.inv.username, 'password': PASSWORD}).status_code, 200)

	def test_pin_sala_dala_5_xave(self):
		self._fo('482915')
		base = {'username': self.inv.username, 'password': PASSWORD, 'setup': True}
		for _ in range(5):
			self.client.post(self.url, {**base, 'pin': '000111'})
		self.assertEqual(self.client.post(self.url, {**base, 'pin': '482915'}).status_code, 400)

	def test_renova_la_troka_pin(self):
		self._fo('482915')
		h = PesoalUser.objects.get(user=self.inv).pin_offline
		perm = OfflinePermission.objects.get(user=self.inv, is_active=True)
		self.client.post(reverse('offline-renew', args=[perm.pk]))
		self.assertEqual(PesoalUser.objects.get(user=self.inv).pin_offline, h)
		body = mail.outbox[-1].alternatives[0][0] if mail.outbox[-1].alternatives else mail.outbox[-1].body
		self.assertNotIn('482915', body)

	def test_utilizador_la_iha_pin_admin_bele_setup_hanesan_uluk(self):
		OfflinePermission.objects.create(user=self.inv, given_by=self.admin)
		r = self.client.post(self.url, {'username': self.inv.username, 'password': PASSWORD, 'setup': True})
		self.assertEqual(r.status_code, 200)
		self.assertFalse(r.json()['pin_admin'])


class HareePinTest(TestCase):
	# Admin / Superadmin haree PIN (utilizador haluha); Investigadór labele; PIN tuan (hash de'it) → mensajen
	def setUp(self):
		setup_master()
		self.admin = make_user(ADMIN)
		self.inv = make_user(INVESTIGADOR)

	def test_admin_haree_pin(self):
		self.client.force_login(self.admin)
		self.client.post(reverse('offline-give'), {'user': self.inv.pk, 'pin': '482915'})
		perm = OfflinePermission.objects.get(user=self.inv, is_active=True)
		pu = PesoalUser.objects.get(user=self.inv)
		self.assertNotIn('482915', pu.pin_offline_enc)                   # enkriptadu iha DB
		with self.assertLogs('smkre.seguransa', level='WARNING') as log:
			r = self.client.post(reverse('offline-pin', args=[perm.pk]))
		self.assertEqual(r.json()['pin'], '482915')
		self.assertIn(self.admin.username, log.output[0])
		self.assertContains(self.client.get(reverse('offline-list')), 'js-pin')
		self.assertEqual(self.client.get(reverse('offline-pin', args=[perm.pk])).status_code, 405)   # POST de'it

	def test_superadmin_bele_investigador_labele(self):
		from users.pin import rai_pin
		perm = OfflinePermission.objects.create(user=self.inv, given_by=self.admin)
		rai_pin(self.inv, '736251')
		self.client.force_login(make_user(SUPERADMIN))
		self.assertEqual(self.client.post(reverse('offline-pin', args=[perm.pk])).json()['pin'], '736251')
		self.client.force_login(self.inv)
		self.assertEqual(self.client.post(reverse('offline-pin', args=[perm.pk])).status_code, 403)

	def test_pin_tuan_hash_deit(self):
		from django.contrib.auth.hashers import make_password
		perm = OfflinePermission.objects.create(user=self.inv, given_by=self.admin)
		PesoalUser.objects.filter(user=self.inv).update(pin_offline=make_password('111222'), pin_offline_enc='')
		self.client.force_login(self.admin)
		d = self.client.post(reverse('offline-pin', args=[perm.pk])).json()
		self.assertNotIn('pin', d)
		self.assertIn('erru', d)
