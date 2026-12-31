from django.contrib import admin

from .models import PaymentReminder


@admin.register(PaymentReminder)
class PaymentReminderAdmin(admin.ModelAdmin):
    list_display = ('customer', 'shop', 'channel', 'status', 'sent_at', 'created_at')
    list_filter = ('shop', 'channel', 'status')
    search_fields = ('customer__name', 'message')
