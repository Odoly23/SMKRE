from django.urls import path
from . import views, views_master

urlpatterns = [
	path('ajax/load-posts/', views.load_post, name='ajax_load_post'),
	path('ajax/load-suku/', views.load_suku, name='ajax_load_suku'),
	path('ajax/load-aldeia/', views.load_aldeia, name='ajax_load_aldeia'),
	path('master/', views_master.masterLista, name='master-lista'),
	path('master/<str:tipu>/', views_master.masterTipu, name='master-tipu'),
	path('master/<str:tipu>/aumenta/', views_master.masterForm, name='master-aumenta'),
	path('master/<str:tipu>/<int:pk>/edita/', views_master.masterForm, name='master-edita'),
	path('master/<str:tipu>/<int:pk>/hamoos/', views_master.masterHamoos, name='master-hamoos'),
]
