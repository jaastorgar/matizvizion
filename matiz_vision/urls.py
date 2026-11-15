from django.contrib import admin
from accounts.auth_login import LoginView
from django.urls import path, include, re_path
from recetas.views import MisRecetasPage, RecetasStaffPage
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from django.conf import settings
from django.conf.urls.static import static
from django.views.static import serve
from core.kpis_views import KpisView

from core.admin_api import admin_router, StatsView
urlpatterns = [
    path('api/admin/', include(admin_router.urls)),
    path('admin/', admin.site.urls),
    # Endpoints JWT Auth (Login nativo de SimpleJWT)
    path('api/auth/login/', LoginView.as_view(), name='token_obtain_pair'),
    path('api/auth/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    # Endpoints de Registro y Perfil
    path('api/accounts/', include('accounts.urls')),
    # API Módulos Base, E-Commerce, Pagos y Agendamiento Clínico
    path('api/core/', include('core.urls')),
    path('api/store/', include('store.urls')),
    path('api/orders/', include('orders.urls')),
    path('api/recetas/', include('recetas.urls')),
    path('mis-recetas/', MisRecetasPage.as_view()),
    path('recetas-staff/', RecetasStaffPage.as_view()),
    path('api/payments/', include('payments.urls')),
    path('api/appointments/', include('appointments.urls')),
    # Inteligencia de negocio (solo ADMIN)
    path('api/admin/kpis/', KpisView.as_view(), name='admin-kpis'),
    # Páginas HTML (capa de presentación)
    path('api/admin/stats/', StatsView.as_view()),
    path('', include('web.urls')),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
else:
    # Respaldo en producción para servir archivos multimedia (recetas, imágenes) si el servidor web no los captura directamente
    urlpatterns += [
        re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT}),
    ]