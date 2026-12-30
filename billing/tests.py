import hashlib
import hmac
import json
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

from inventory.models import Product, Shop

from .models import Bill, Customer, KhataEntry, Payment, PaymentIntent

User = get_user_model()


class BillingAndKhataAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='owner', password='Password#123')
        self.shop = Shop.objects.create(owner=self.owner, name='Sharma Kirana')
        self.rice = Product.objects.create(
            shop=self.shop, sku='RICE-01', name='Rice', unit=Product.Unit.KG, price_paise=6000, stock=10000
        )
        self.soap = Product.objects.create(
            shop=self.shop, sku='SOAP-01', name='Soap', unit=Product.Unit.PIECE, price_paise=3000, stock=20
        )
        self.rahul = Customer.objects.create(
            shop=self.shop, name='Rahul', phone='9876543210', email='rahul@example.com', credit_limit_paise=200000
        )

        self.other_owner = User.objects.create_user(username='other', password='Password#123')
        self.other_shop = Shop.objects.create(owner=self.other_owner, name='Other Shop')
        self.other_customer = Customer.objects.create(shop=self.other_shop, name='Vikram', phone='9999999999')

        token = AccessToken.for_user(self.owner)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')

    def test_cash_bill_deducts_stock_and_returns_receipt(self):
        resp = self.client.post(
            '/api/bills/',
            {
                'payment_mode': 'cash',
                'line_items': [
                    {'product': self.rice.id, 'quantity': 2000},
                    {'product': self.soap.id, 'quantity': 2},
                ],
            },
            format='json',
        )
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.data['total_paise'], 18000)
        self.assertEqual(resp.data['due_paise'], 0)
        self.assertEqual(resp.data['bill_number'], 'INV-0001')

        self.rice.refresh_from_db()
        self.soap.refresh_from_db()
        self.assertEqual(self.rice.stock, 8000)
        self.assertEqual(self.soap.stock, 18)

        receipt = self.client.get(f"/api/bills/{resp.data['id']}/receipt/")
        self.assertEqual(receipt.status_code, status.HTTP_200_OK)
        self.assertEqual(receipt.data['formatted_total'], '₹180')

    def test_insufficient_stock_and_duplicate_bill_rejected(self):
        too_much = self.client.post(
            '/api/bills/',
            {
                'payment_mode': 'cash',
                'line_items': [{'product': self.soap.id, 'quantity': 50}],
            },
            format='json',
        )
        self.assertEqual(too_much.status_code, status.HTTP_400_BAD_REQUEST)
        self.soap.refresh_from_db()
        self.assertEqual(self.soap.stock, 20)

        first = self.client.post(
            '/api/bills/',
            {
                'payment_mode': 'cash',
                'client_request_id': 'bill-dup-1',
                'line_items': [{'product': self.soap.id, 'quantity': 1}],
            },
            format='json',
        )
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)

        second = self.client.post(
            '/api/bills/',
            {
                'payment_mode': 'cash',
                'client_request_id': 'bill-dup-1',
                'line_items': [{'product': self.soap.id, 'quantity': 1}],
            },
            format='json',
        )
        self.assertEqual(second.status_code, status.HTTP_409_CONFLICT)

    def test_credit_bill_and_paisa_mila_partial_and_full_repayment(self):
        bill = self.client.post(
            '/api/bills/',
            {
                'payment_mode': 'partial',
                'customer': self.rahul.id,
                'paid_paise': 2000,
                'line_items': [{'product': self.rice.id, 'quantity': 2000}],
            },
            format='json',
        )
        self.assertEqual(bill.status_code, status.HTTP_201_CREATED)
        self.assertEqual(bill.data['due_paise'], 10000)

        self.rahul.refresh_from_db()
        self.assertEqual(self.rahul.outstanding_paise, 10000)

        # Preview does not mutate balance.
        preview = self.client.post(
            '/api/payments/preview/',
            {'customer': self.rahul.id, 'amount_paise': 4000, 'idempotency_key': 'pay-1'},
            format='json',
        )
        self.assertEqual(preview.status_code, status.HTTP_200_OK)
        self.assertEqual(preview.data['balance_after_paise'], 6000)
        self.assertFalse(preview.data['is_full_repayment'])
        self.rahul.refresh_from_db()
        self.assertEqual(self.rahul.outstanding_paise, 10000)

        # Confirm partial repayment.
        pay1 = self.client.post(
            '/api/payments/',
            {'customer': self.rahul.id, 'amount_paise': 4000, 'method': 'cash', 'idempotency_key': 'pay-1'},
            format='json',
        )
        self.assertEqual(pay1.status_code, status.HTTP_201_CREATED)
        self.assertEqual(pay1.data['receipt_number'], 'PAY-0001')
        self.assertEqual(pay1.data['balance_after_paise'], 6000)

        # Duplicate prevented.
        dup = self.client.post(
            '/api/payments/',
            {'customer': self.rahul.id, 'amount_paise': 4000, 'idempotency_key': 'pay-1'},
            format='json',
        )
        self.assertEqual(dup.status_code, status.HTTP_409_CONFLICT)

        # Overpayment prevented.
        over = self.client.post(
            '/api/payments/',
            {'customer': self.rahul.id, 'amount_paise': 7000},
            format='json',
        )
        self.assertEqual(over.status_code, status.HTTP_400_BAD_REQUEST)

        # Full repayment of remainder.
        pay2 = self.client.post(
            '/api/payments/',
            {'customer': self.rahul.id, 'amount_paise': 6000, 'method': 'upi', 'reference': 'UTR123'},
            format='json',
        )
        self.assertEqual(pay2.status_code, status.HTTP_201_CREATED)
        self.rahul.refresh_from_db()
        self.assertEqual(self.rahul.outstanding_paise, 0)

        receipt = self.client.get(f"/api/payments/{pay2.data['id']}/receipt/")
        self.assertEqual(receipt.status_code, status.HTTP_200_OK)
        self.assertEqual(receipt.data['formatted_balance_after'], '₹0')

        khata = self.client.get(f'/api/customers/{self.rahul.id}/khata/')
        self.assertEqual(khata.status_code, status.HTTP_200_OK)
        self.assertEqual(khata.data['count'], 3)

    def test_overdue_dashboard_and_shop_isolation(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        self.client.post(
            '/api/bills/',
            {
                'payment_mode': 'credit',
                'customer': self.rahul.id,
                'due_date': yesterday.isoformat(),
                'line_items': [{'product': self.rice.id, 'quantity': 1000}],
            },
            format='json',
        )

        overdue = self.client.get('/api/customers/overdue/')
        self.assertEqual(overdue.status_code, status.HTTP_200_OK)
        self.assertEqual(len(overdue.data), 1)
        self.assertEqual(overdue.data[0]['customer_name'], 'Rahul')

        summary = self.client.get('/api/dashboard/summary/')
        self.assertEqual(summary.status_code, status.HTTP_200_OK)
        self.assertEqual(summary.data['today_sales_paise'], 6000)
        self.assertEqual(summary.data['pending_udhari_paise'], 6000)
        self.assertEqual(summary.data['overdue_customers_count'], 1)

        # Shop isolation on customer endpoints.
        self.assertEqual(
            self.client.get(f'/api/customers/{self.other_customer.id}/').status_code,
            status.HTTP_404_NOT_FOUND,
        )

    @override_settings(PAYMENT_WEBHOOK_SECRET='test-webhook-secret')
    def test_payment_intent_webhook_reconciliation_with_hmac(self):
        self.client.post(
            '/api/bills/',
            {
                'payment_mode': 'credit',
                'customer': self.rahul.id,
                'line_items': [{'product': self.rice.id, 'quantity': 1000}],
            },
            format='json',
        )
        intent = self.client.post(
            '/api/payment-intents/',
            {'customer': self.rahul.id, 'external_order_id': 'ord_001', 'amount_paise': 6000},
            format='json',
        )
        self.assertEqual(intent.status_code, status.HTTP_201_CREATED)

        payload = json.dumps(
            {'external_order_id': 'ord_001', 'external_payment_id': 'pay_xyz', 'status': 'captured'}
        ).encode('utf-8')
        bad = self.client.post(
            '/api/payments/webhook/',
            data=payload,
            content_type='application/json',
            HTTP_X_KIRANA_SIGNATURE='wrong',
        )
        self.assertEqual(bad.status_code, status.HTTP_403_FORBIDDEN)

        sig = hmac.new(b'test-webhook-secret', payload, hashlib.sha256).hexdigest()
        ok = self.client.post(
            '/api/payments/webhook/',
            data=payload,
            content_type='application/json',
            HTTP_X_KIRANA_SIGNATURE=sig,
        )
        self.assertEqual(ok.status_code, status.HTTP_200_OK)
        self.assertEqual(ok.data['status'], PaymentIntent.Status.RECONCILED)
        self.rahul.refresh_from_db()
        self.assertEqual(self.rahul.outstanding_paise, 0)

        # Idempotent replay creates no second payment.
        replay = self.client.post(
            '/api/payments/webhook/',
            data=payload,
            content_type='application/json',
            HTTP_X_KIRANA_SIGNATURE=sig,
        )
        self.assertEqual(replay.status_code, status.HTTP_200_OK)
        self.assertEqual(Payment.objects.filter(shop=self.shop).count(), 1)
