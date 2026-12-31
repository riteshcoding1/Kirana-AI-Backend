from django.contrib.auth import get_user_model
from django.test import TestCase

from billing.models import Customer
from billing.services import create_bill, record_payment
from inventory.models import Product, Shop

User = get_user_model()


class WebUITests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='ramesh', first_name='Ramesh', password='Password#123'
        )
        self.shop = Shop.objects.create(owner=self.user, name='Ramesh Kirana')
        self.rice = Product.objects.create(
            shop=self.shop, sku='RICE-01', name='Rice', unit=Product.Unit.KG, price_paise=6000, stock=5000
        )
        self.rahul = Customer.objects.create(shop=self.shop, name='Rahul')
        self.bill = create_bill(
            shop=self.shop,
            items=[{'product': self.rice, 'quantity': 1000}],
            payment_mode='credit',
            customer=self.rahul,
        )
        self.payment = record_payment(
            shop=self.shop, customer=self.rahul, amount_paise=2000, method='cash'
        )

    def test_anonymous_redirects_to_login(self):
        resp = self.client.get('/')
        self.assertRedirects(resp, '/login/?next=/')

    def test_all_screens_and_receipts_render_for_authenticated_owner(self):
        self.client.force_login(self.user)

        home = self.client.get('/')
        self.assertEqual(home.status_code, 200)
        self.assertContains(home, 'Ramesh जी!')
        self.assertContains(home, 'Rahul ki kitni udhari baki hai?')

        for path in ('/billing/', '/inventory/', '/khata/', f'/khata/?customer={self.rahul.id}', '/more/'):
            self.assertEqual(self.client.get(path).status_code, 200)

        bill_receipt = self.client.get(f'/bills/{self.bill.id}/receipt/')
        self.assertEqual(bill_receipt.status_code, 200)
        self.assertContains(bill_receipt, self.bill.bill_number)

        pay_receipt = self.client.get(f'/payments/{self.payment.id}/receipt/')
        self.assertEqual(pay_receipt.status_code, 200)
        self.assertContains(pay_receipt, self.payment.receipt_number)

    def test_receipts_are_isolated_per_shop(self):
        other = User.objects.create_user(username='other', password='Password#123')
        Shop.objects.create(owner=other, name='Other Shop')
        self.client.force_login(other)
        self.assertEqual(self.client.get(f'/bills/{self.bill.id}/receipt/').status_code, 404)
        self.assertEqual(self.client.get(f'/payments/{self.payment.id}/receipt/').status_code, 404)
