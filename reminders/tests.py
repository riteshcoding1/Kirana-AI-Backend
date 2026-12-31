from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from billing.models import Customer
from billing.services import create_bill
from inventory.models import Product, Shop

User = get_user_model()


class ReminderAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='owner', password='Password#123')
        self.shop = Shop.objects.create(owner=self.owner, name='Sharma Kirana')
        self.rice = Product.objects.create(
            shop=self.shop, sku='RICE-01', name='Rice', unit=Product.Unit.KG, price_paise=6000, stock=5000
        )
        self.rahul = Customer.objects.create(
            shop=self.shop, name='Rahul', phone='9876543210', email='rahul@example.com'
        )
        create_bill(
            shop=self.shop,
            items=[{'product': self.rice, 'quantity': 1000}],
            payment_mode='credit',
            customer=self.rahul,
            due_date=timezone.localdate() - timedelta(days=2),
        )
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(self.owner)}')

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_email_reminder_and_whatsapp_draft(self):
        wa = self.client.post(
            '/api/reminders/',
            {'customer': self.rahul.id, 'channel': 'whatsapp'},
            format='json',
        )
        self.assertEqual(wa.status_code, status.HTTP_201_CREATED)
        self.assertIn('wa.me/919876543210', wa.data['whatsapp_url'])
        wa_send = self.client.post(f"/api/reminders/{wa.data['id']}/send/")
        self.assertEqual(wa_send.status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(wa_send.data['status'], 'draft')

        em = self.client.post(
            '/api/reminders/',
            {'customer': self.rahul.id, 'channel': 'email'},
            format='json',
        )
        em_send = self.client.post(f"/api/reminders/{em.data['id']}/send/")
        self.assertEqual(em_send.status_code, status.HTTP_200_OK)
        self.assertEqual(em_send.data['status'], 'sent')
        self.assertEqual(len(mail.outbox), 1)

    def test_draft_overdue_reminders(self):
        resp = self.client.post('/api/reminders/draft-overdue/', {'channel': 'whatsapp'}, format='json')
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(len(resp.data), 1)
        self.assertIn('overdue', resp.data[0]['message'])
