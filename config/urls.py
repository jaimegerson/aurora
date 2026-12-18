from django.urls import include, path

urlpatterns = [
    path('admin/', include('backoffice.urls')),
    path('', include('accounts.urls')),
    path('', include('billing.urls')),
    path('', include('core.urls')),
]
