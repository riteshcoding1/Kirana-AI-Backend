from django.conf import settings
from django.db import models

from inventory.models import Shop


class ConversationMessage(models.Model):
    class Role(models.TextChoices):
        USER = 'user', 'User'
        ASSISTANT = 'assistant', 'Assistant'

    shop = models.ForeignKey(Shop, on_delete=models.PROTECT, related_name='conversation_messages')
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    role = models.CharField(max_length=12, choices=Role.choices)
    text = models.TextField()
    intent = models.CharField(max_length=40, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self):
        return f'{self.role}: {self.text[:40]}'


class PendingAction(models.Model):
    class ActionType(models.TextChoices):
        CREATE_BILL = 'create_bill', 'Create bill'
        RECORD_PAYMENT = 'record_payment', 'Record payment'
        ADD_STOCK = 'add_stock', 'Add stock receipt'

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        CONFIRMED = 'confirmed', 'Confirmed'
        CANCELLED = 'cancelled', 'Cancelled'

    shop = models.ForeignKey(Shop, on_delete=models.PROTECT, related_name='pending_actions')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    action_type = models.CharField(max_length=24, choices=ActionType.choices)
    summary = models.CharField(max_length=255)
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    result = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f'{self.action_type} ({self.status}): {self.summary}'
