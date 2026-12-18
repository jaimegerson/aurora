from django.urls import path

from core import views_account as acc

urlpatterns = [
    path('planos/', acc.plans, name='plans'),
    path('planos/cupao/', acc.coupon, name='coupon'),
]
