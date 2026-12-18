from django.urls import path

from . import sms_api, views

urlpatterns = [
    path('entrar/', views.login_view, name='login'),
    path('registo/', views.choose, name='register'),
    path('registo/<str:type>/', views.register, name='register_form'),
    path('verificar/', views.otp_view, name='otp'),
    path('verificar/reenviar/', views.otp_resend, name='otp_resend'),
    path('api/sms/proximo/', sms_api.next_message, name='sms_next'),
    path('api/sms/<int:pk>/feito/', sms_api.done, name='sms_done'),
    path('sair/', views.logout_view, name='logout'),
]
