from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase

from .models import Product, Shop


class ProductTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username='shop-owner')
        self.shop = Shop.objects.create(owner=user, name='Kirana Shop')

    def create_product(self, shop=None, price_paise=6000):
        return Product.objects.create(
            shop=shop or self.shop,
            sku='RICE-01',
            name='Rice',
            unit=Product.Unit.KG,
            price_paise=price_paise,
        )

    def test_new_product_starts_with_zero_stock(self):
        product = self.create_product()
        self.assertEqual(product.stock, 0)
        self.assertEqual(product.price_paise, 6000)

    def test_sku_is_unique_within_shop(self):
        self.create_product()
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.create_product()

    def test_same_sku_allowed_in_another_shop(self):
        self.create_product()
        user = get_user_model().objects.create_user(username='another-owner')
        shop = Shop.objects.create(owner=user, name='Another Shop')
        self.create_product(shop=shop)
        self.assertEqual(Product.objects.filter(sku='RICE-01').count(), 2)

    def test_search_by_name_or_sku(self):
        rice = self.create_product()
        Product.objects.create(
            shop=self.shop, sku='SOAP-01', name='Soap',
            unit=Product.Unit.PIECE, price_paise=3000,
        )
        products = Product.objects.for_owner(self.shop.owner)
        self.assertEqual(list(products.search(' riCe ')), [rice])
        self.assertEqual(list(products.search('rice-0')), [rice])
        self.assertEqual(products.search(' ').count(), 2)
        self.assertFalse(products.search('tea').exists())

    def test_search_is_scoped_to_shop_owner(self):
        rice = self.create_product()
        user = get_user_model().objects.create_user(username='second-owner')
        shop = Shop.objects.create(owner=user, name='Second Shop')
        self.create_product(shop=shop)

        products = Product.objects.for_owner(self.shop.owner).search('rice')
        self.assertEqual(list(products), [rice])

    def test_product_price_must_be_positive(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.create_product(price_paise=0)


class InventoryAdminTests(TestCase):
    def setUp(self):
        self.owner = get_user_model().objects.create_user(username='owner')
        self.shop = Shop.objects.create(owner=self.owner, name='Test Shop')
        Product.objects.create(
            shop=self.shop, sku='RICE-01', name='Rice',
            unit=Product.Unit.KG, price_paise=6000,
        )
        Product.objects.create(
            shop=self.shop, sku='SOAP-01', name='Soap',
            unit=Product.Unit.PIECE, price_paise=3000,
        )

    def test_admin_can_search_products(self):
        admin_user = get_user_model().objects.create_superuser(username='admin')
        self.client.force_login(admin_user)
        response = self.client.get('/admin/inventory/product/', {'q': 'RICE-01'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'RICE-01')
        self.assertNotContains(response, 'SOAP-01')

    def test_shop_owner_cannot_access_admin(self):
        self.client.force_login(self.owner)
        response = self.client.get('/admin/inventory/product/')
        self.assertRedirects(
            response, '/admin/login/?next=/admin/inventory/product/'
        )
