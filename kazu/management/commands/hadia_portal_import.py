"""Hadia kazu import Excel tuan ne'ebé subar husi portal tanba la iha "Konsentimentu" (regra tuan).
Regra foun (hanesan input manuál): kazu hotu mosu iha portal, exetu "La publika iha portal = Sin".

  python manage.py hadia_portal_import            # haree de'it (la muda buat ida)
  python manage.py hadia_portal_import --aplika   # muda

La muda: kazu ne'ebé Excel marka "La publika = Sin", no kazu ne'ebé staf muda portal ona hafoin import.
"""
from django.core.cache import cache
from django.core.management.base import BaseCommand
from django.db import transaction
from kazu.models import Kazu, KazuHistoria
from kazu.models.importa import KazuImport


class Command(BaseCommand):
	help = 'Hatudu iha portal kazu import Excel ne\'ebé subar tanba regra konsentimentu tuan.'

	def add_arguments(self, parser):
		parser.add_argument('--aplika', action='store_true', help='Muda duni (la iha: haree de\'it)')

	def handle(self, *args, **o):
		total, lista = 0, []
		for imp in KazuImport.objects.filter(status=KazuImport.REMATA).order_by('created_at'):
			# liña ne'ebé Excel marka "La publika = Sin" → la muda
			sin = [r['dadus'] for r in imp.dadus or [] if r.get('ok') and r['dadus'].get('la_publika')]
			kode_sin = {d.get('kode_excel') for d in sin if d.get('kode_excel')}
			ref_sin = {d.get('referensia_rbr') for d in sin if d.get('referensia_rbr')}
			if len(kode_sin | ref_sin) < len(sin):
				self.stdout.write(self.style.WARNING(f'  {imp.naran_file}: liña "La publika" laiha ID — la muda (hadia manuál)'))
				continue
			qs = imp.kazu_set.filter(la_publika=True).exclude(kode__in=kode_sin).exclude(referensia_rbr__in=ref_sin)
			# staf muda portal ona (istória "Portal…") → respeita
			muda_ona = KazuHistoria.objects.filter(kazu__in=qs, tipu=KazuHistoria.EDITA, nota__icontains='portal').values('kazu_id')
			qs = qs.exclude(pk__in=muda_ona)
			n = qs.count()
			if n:
				lista.append((imp, list(qs.values_list('pk', flat=True))))
				total += n
				self.stdout.write(f'  {imp.naran_file}: {n} kazu')
		if not o['aplika']:
			self.stdout.write(self.style.SUCCESS(f'Total {total} kazu import sei mosu iha portal. Hala\'o ho --aplika atu muda.'))
			return
		with transaction.atomic():
			for imp, pks in lista:
				Kazu.objects.filter(pk__in=pks).update(la_publika=False)
		cache.clear()                                       # portal / mapa hatudu kedas
		self.stdout.write(self.style.SUCCESS(f'Hadia ona: {total} kazu import agora mosu iha portal (kazu aprovadu / verifikadu).'))
