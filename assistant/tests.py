from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from billing.models import Customer
from billing.services import create_bill
from inventory.models import Product, Shop

User = get_user_model()


class AssistantAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='ramesh', password='Password#123')
        self.shop = Shop.objects.create(owner=self.owner, name='Ramesh Kirana')
        self.rice = Product.objects.create(
            shop=self.shop,
            sku='RICE-01',
            name='Rice',
            unit=Product.Unit.KG,
            price_paise=6000,
            stock=10000,
            low_stock_threshold=1000,
        )
        self.soap = Product.objects.create(
            shop=self.shop,
            sku='SOAP-01',
            name='Soap',
            unit=Product.Unit.PIECE,
            price_paise=3000,
            stock=2,
            low_stock_threshold=5,
        )
        self.rahul = Customer.objects.create(shop=self.shop, name='Rahul', phone='9876543210')
        create_bill(
            shop=self.shop,
            items=[{'product': self.rice, 'quantity': 10000}],
            payment_mode='credit',
            customer=self.rahul,
            due_date=timezone.localdate() - timedelta(days=1),
        )
        # Restock rice for subsequent voice bill tests.
        self.rice.stock = 10000
        self.rice.save(update_fields=['stock'])

        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {AccessToken.for_user(self.owner)}')

    def test_hinglish_queries_and_history(self):
        bal = self.client.post(
            '/api/assistant/message/', {'text': 'Rahul ki kitni udhari baki hai?'}, format='json'
        )
        self.assertEqual(bal.status_code, status.HTTP_200_OK)
        self.assertEqual(bal.data['intent'], 'customer_balance')
        self.assertIn('₹600', bal.data['reply'])

        price = self.client.post(
            '/api/assistant/message/', {'text': 'chawal ka rate kya hai?'}, format='json'
        )
        self.assertEqual(price.data['intent'], 'price_lookup')
        self.assertIn('₹60/kg', price.data['reply'])

        sales = self.client.post(
            '/api/assistant/message/', {'text': 'Aaj kitni sale hui?'}, format='json'
        )
        self.assertEqual(sales.data['intent'], 'today_sales')

        overdue = self.client.post(
            '/api/assistant/message/', {'text': 'Kiska payment overdue hai?'}, format='json'
        )
        self.assertEqual(overdue.data['intent'], 'overdue')
        self.assertIn('Rahul', overdue.data['reply'])

        history = self.client.get('/api/assistant/history/')
        self.assertEqual(history.data['count'], 8)

    def test_voice_bill_and_repayment_require_confirmation(self):
        bill_draft = self.client.post(
            '/api/assistant/message/', {'text': '2 kilo chawal ka bill banao.'}, format='json'
        )
        self.assertEqual(bill_draft.status_code, status.HTTP_200_OK)
        self.assertEqual(bill_draft.data['intent'], 'create_bill')
        action_id = bill_draft.data['pending_action']['id']

        # Stock unchanged until confirmed.
        self.rice.refresh_from_db()
        self.assertEqual(self.rice.stock, 10000)

        confirmed = self.client.post(f'/api/assistant/actions/{action_id}/confirm/')
        self.assertEqual(confirmed.status_code, status.HTTP_200_OK)
        self.assertEqual(confirmed.data['status'], 'confirmed')
        self.rice.refresh_from_db()
        self.assertEqual(self.rice.stock, 8000)

        # Repayment card & confirm.
        pay_draft = self.client.post(
            '/api/assistant/message/', {'text': 'Rahul se 500 rupaye mile.'}, format='json'
        )
        self.assertEqual(pay_draft.data['intent'], 'repayment')
        pay_action_id = pay_draft.data['pending_action']['id']
        self.rahul.refresh_from_db()
        self.assertEqual(self.rahul.outstanding_paise, 60000)

        self.client.post(f'/api/assistant/actions/{pay_action_id}/confirm/')
        self.rahul.refresh_from_db()
        self.assertEqual(self.rahul.outstanding_paise, 10000)

    def test_invoice_scan_drafts_and_confirms_stock_receipt(self):
        scan = self.client.post(
            '/api/assistant/invoice-scan/',
            {'supplier_name': 'Metro Wholesale', 'text': 'Rice 10 kg @ 55\nSoap 20 pc @ 24'},
            format='json',
        )
        self.assertEqual(scan.status_code, status.HTTP_201_CREATED)
        self.assertIn('+10 kg Rice', scan.data['pending_action']['summary'])
        self.assertNotIn('E+1', scan.data['pending_action']['summary'])

        confirm = self.client.post(
            f"/api/assistant/actions/{scan.data['pending_action']['id']}/confirm/"
        )
        self.assertEqual(confirm.status_code, status.HTTP_200_OK)
        self.rice.refresh_from_db()
        self.soap.refresh_from_db()
        self.assertEqual(self.rice.stock, 20000)
        self.assertEqual(self.soap.stock, 22)
