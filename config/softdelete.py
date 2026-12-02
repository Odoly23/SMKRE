"""Soft delete (Lixeira): dadus ne'ebé "hamoos" subar husi utilizador hotu; Superadmin de'it haree iha Lixeira,
bele restore ka hamoos permanente.

  Modelu.objects  → dadus ativu de'it (default: lista, relatóriu, portal, API, formuláriu)
  Modelu.todos    → hotu, inklui iha Lixeira (Lixeira, ID livre / unique, backup)
FK (ex. evidensia.kazu) uza base manager → sei bele asesu objetu iha Lixeira."""
from django.conf import settings
from django.db import models


class LaHamoosManager(models.Manager):
	def get_queryset(self):
		return super().get_queryset().filter(hamoos_iha__isnull=True)


class SoftDeleteModel(models.Model):
	hamoos_iha = models.DateTimeField(null=True, blank=True, editable=False, db_index=True, verbose_name='Hamoos iha (Lixeira)')
	hamoos_husi = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, editable=False,
		on_delete=models.SET_NULL, related_name='+', verbose_name='Hamoos husi')

	objects = LaHamoosManager()
	todos = models.Manager()

	class Meta:
		abstract = True

	@property
	def iha_lixeira(self):
		return self.hamoos_iha is not None
