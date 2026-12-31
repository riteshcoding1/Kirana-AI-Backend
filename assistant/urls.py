from django.urls import path

from .views import (
    AssistantHistoryView,
    AssistantMessageView,
    InvoiceScanView,
    PendingActionCancelView,
    PendingActionConfirmView,
)

urlpatterns = [
    path('message/', AssistantMessageView.as_view(), name='assistant-message'),
    path('history/', AssistantHistoryView.as_view(), name='assistant-history'),
    path('invoice-scan/', InvoiceScanView.as_view(), name='assistant-invoice-scan'),
    path('actions/<int:pk>/confirm/', PendingActionConfirmView.as_view(), name='assistant-action-confirm'),
    path('actions/<int:pk>/cancel/', PendingActionCancelView.as_view(), name='assistant-action-cancel'),
]
