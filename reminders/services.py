import re
from urllib.parse import quote

from django.conf import settings
from django.core.mail import send_mail
from django.utils import timezone

from billing.services import format_paise

from .models import PaymentReminder


def build_reminder_message(*, shop_name, customer_name, outstanding_paise, oldest_due_date=None):
    amount_str = format_paise(outstanding_paise)
    if oldest_due_date:
        due_text = (
            oldest_due_date.isoformat() if hasattr(oldest_due_date, 'isoformat') else str(oldest_due_date)
        )
        return (
            f'Namaste {customer_name} ji, {shop_name} par aapki {amount_str} ki udhari '
            f'({due_text} se overdue) baki hai. Kripya suvidha anusar bhugtan kar dein. Dhanyawad!'
        )
    return (
        f'Namaste {customer_name} ji, {shop_name} par aapki {amount_str} ki udhari baki hai. '
        f'Kripya suvidha anusar bhugtan kar dein. Dhanyawad!'
    )


def build_whatsapp_url(phone, message):
    digits = re.sub(r'\D+', '', phone or '')
    if not digits:
        return ''
    if len(digits) == 10:
        digits = f'91{digits}'
    return f'https://wa.me/{digits}?text={quote(message)}'


def create_reminder(*, shop, customer, channel=PaymentReminder.Channel.WHATSAPP, message='', oldest_due_date=None):
    text = (message or '').strip() or build_reminder_message(
        shop_name=shop.name,
        customer_name=customer.name,
        outstanding_paise=customer.outstanding_paise,
        oldest_due_date=oldest_due_date,
    )
    wa_url = build_whatsapp_url(customer.phone, text) if channel == PaymentReminder.Channel.WHATSAPP else ''
    return PaymentReminder.objects.create(
        shop=shop,
        customer=customer,
        channel=channel,
        message=text,
        status=PaymentReminder.Status.DRAFT,
        whatsapp_url=wa_url,
    )


def dispatch_reminder(reminder):
    if reminder.channel == PaymentReminder.Channel.EMAIL:
        if not reminder.customer.email:
            reminder.status = PaymentReminder.Status.FAILED
            reminder.error_message = 'Customer email address is missing.'
            reminder.save(update_fields=['status', 'error_message'])
            return reminder, False
        try:
            send_mail(
                subject=f'Payment reminder from {reminder.shop.name}',
                message=reminder.message,
                from_email=getattr(settings, 'DEFAULT_FROM_EMAIL', 'no-reply@kirana-ai.local'),
                recipient_list=[reminder.customer.email],
                fail_silently=False,
            )
            reminder.status = PaymentReminder.Status.SENT
            reminder.sent_at = timezone.now()
            reminder.error_message = ''
            reminder.save(update_fields=['status', 'sent_at', 'error_message'])
            return reminder, True
        except Exception as exc:
            reminder.status = PaymentReminder.Status.FAILED
            reminder.error_message = str(exc)[:255]
            reminder.save(update_fields=['status', 'error_message'])
            return reminder, False

    # WhatsApp requires external provider credentials (e.g. Meta Cloud API / Twilio).
    # Without them we keep status as draft and provide the ready-to-open wa.me deep link.
    if not getattr(settings, 'WHATSAPP_API_URL', ''):
        reminder.whatsapp_url = build_whatsapp_url(reminder.customer.phone, reminder.message)
        reminder.error_message = (
            'WHATSAPP_API_URL not configured; open whatsapp_url to send manually.'
        )
        reminder.save(update_fields=['whatsapp_url', 'error_message'])
        return reminder, False

    reminder.error_message = (
        'External WhatsApp HTTP dispatch is disabled in local mode; configure a provider worker.'
    )
    reminder.save(update_fields=['error_message'])
    return reminder, False
