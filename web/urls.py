from django.urls import path

from .views import (
    bill_receipt_view,
    billing_view,
    home_view,
    inventory_view,
    khata_view,
    login_view,
    logout_view,
    more_view,
    payment_receipt_view,
    register_view,
)

urlpatterns = [
    path('login/', login_view, name='web-login'),
    path('register/', register_view, name='web-register'),
    path('logout/', logout_view, name='web-logout'),
    path('', home_view, name='web-home'),
    path('billing/', billing_view, name='web-billing'),
    path('inventory/', inventory_view, name='web-inventory'),
    path('khata/', khata_view, name='web-khata'),
    path('more/', more_view, name='web-more'),
    path('bills/<int:pk>/receipt/', bill_receipt_view, name='web-bill-receipt'),
    path('payments/<int:pk>/receipt/', payment_receipt_view, name='web-payment-receipt'),
]
