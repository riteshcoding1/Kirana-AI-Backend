from django.db import models

from billing.models import Customer
from inventory.models import Shop


class PaymentReminder(models.Model):
    class Channel(models.TextChoices):
        WHATSAPP = 'whatsapp', 'WhatsApp'
        EMAIL = 'email', 'Email'

    class Status(models.TextChoices):
        DRAFT = 'draft', 'Draft'
        SENT = 'sent', 'Sent'
        FAILED = 'failed', 'Failed'

    shop = models.ForeignKey(Shop, on_delete=models.PROTECT, related_name='payment_reminders')
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name='payment_reminders')
    channel = models.CharField(max_length=16, choices=Channel.choices, default=Channel.WHATSAPP)
    message = models.TextField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    whatsapp_url = models.URLField(max_length=500, blank=True)
    error_message = models.CharField(max_length=255, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f'{self.customer.name} ({self.channel}, {self.status})'
