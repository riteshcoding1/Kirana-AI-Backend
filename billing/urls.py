from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import (
    BillViewSet,
    CustomerViewSet,
    DashboardSummaryView,
    PaymentIntentViewSet,
    PaymentViewSet,
    PaymentWebhookView,
)

router = DefaultRouter()
router.register('customers', CustomerViewSet, basename='customer')
router.register('bills', BillViewSet, basename='bill')
router.register('payments', PaymentViewSet, basename='payment')
router.register('payment-intents', PaymentIntentViewSet, basename='payment-intent')

urlpatterns = [
    path('dashboard/summary/', DashboardSummaryView.as_view(), name='dashboard-summary'),
    path('payments/webhook/', PaymentWebhookView.as_view(), name='payment-webhook'),
    *router.urls,
]
