from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient
from rest_framework_simplejwt.tokens import AccessToken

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


class ProductAPITests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.client = APIClient()
        self.owner = User.objects.create_user(username='owner-one', password='Password#123')
        self.shop = Shop.objects.create(owner=self.owner, name='Shop One')
        self.rice = Product.objects.create(
            shop=self.shop,
            sku='RICE-01',
            name='Rice',
            unit=Product.Unit.KG,
            price_paise=6000,
            stock=5000,
        )
        self.soap = Product.objects.create(
            shop=self.shop,
            sku='SOAP-01',
            name='Soap',
            unit=Product.Unit.PIECE,
            price_paise=3000,
            stock=20,
        )

        self.other_owner = User.objects.create_user(username='owner-two', password='Password#123')
        self.other_shop = Shop.objects.create(owner=self.other_owner, name='Shop Two')
        self.other_rice = Product.objects.create(
            shop=self.other_shop,
            sku='RICE-01',
            name='Basmati Rice',
            unit=Product.Unit.KG,
            price_paise=12000,
            stock=1000,
        )

    def authenticate_jwt(self, user):
        token = AccessToken.for_user(user)
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {token}')

    def test_requires_authentication_and_valid_token(self):
        self.assertEqual(self.client.get('/api/products/').status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(
            self.client.get(f'/api/products/{self.rice.id}/').status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

        self.client.credentials(HTTP_AUTHORIZATION='Bearer bad-token')
        self.assertEqual(self.client.get('/api/products/').status_code, status.HTTP_401_UNAUTHORIZED)

        expired = AccessToken.for_user(self.owner)
        expired.set_exp(lifetime=timedelta(seconds=-10))
        self.client.credentials(HTTP_AUTHORIZATION=f'Bearer {expired}')
        self.assertEqual(self.client.get('/api/products/').status_code, status.HTTP_401_UNAUTHORIZED)

    def test_list_and_search_are_scoped_to_authenticated_shop(self):
        self.authenticate_jwt(self.owner)
        listing = self.client.get('/api/products/')
        self.assertEqual(listing.status_code, status.HTTP_200_OK)
        self.assertEqual(listing.data['count'], 2)
        self.assertEqual(
            [item['id'] for item in listing.data['results']], [self.rice.id, self.soap.id]
        )

        by_name = self.client.get('/api/products/', {'search': ' riCe '})
        self.assertEqual([item['id'] for item in by_name.data['results']], [self.rice.id])

        by_sku = self.client.get('/api/products/', {'search': 'soap-0'})
        self.assertEqual([item['id'] for item in by_sku.data['results']], [self.soap.id])

        by_unit = self.client.get('/api/products/', {'unit': 'L'})
        self.assertEqual(by_unit.data['count'], 0)

        blank = self.client.get('/api/products/', {'search': '   '})
        self.assertEqual(blank.data['count'], 2)

    def test_low_stock_filter_and_stock_receipt_updates_stock_atomically(self):
        self.authenticate_jwt(self.owner)
        self.rice.low_stock_threshold = 6000
        self.rice.save(update_fields=['low_stock_threshold'])

        low = self.client.get('/api/products/', {'low_stock': 'true'})
        self.assertEqual(low.status_code, status.HTTP_200_OK)
        self.assertEqual([item['id'] for item in low.data['results']], [self.rice.id])

        receipt = self.client.post(
            '/api/stock-receipts/',
            {
                'supplier_name': 'Wholesale Agro',
                'reference': 'GRN-1',
                'client_request_id': 'req-grn-1',
                'items': [{'product': self.rice.id, 'quantity': 2000, 'unit_cost_paise': 5000}],
            },
            format='json',
        )
        self.assertEqual(receipt.status_code, status.HTTP_201_CREATED)
        self.assertEqual(receipt.data['total_cost_paise'], 10000)
        self.rice.refresh_from_db()
        self.assertEqual(self.rice.stock, 7000)

        duplicate = self.client.post(
            '/api/stock-receipts/',
            {
                'client_request_id': 'req-grn-1',
                'items': [{'product': self.rice.id, 'quantity': 2000}],
            },
            format='json',
        )
        self.assertEqual(duplicate.status_code, status.HTTP_400_BAD_REQUEST)
        self.rice.refresh_from_db()
        self.assertEqual(self.rice.stock, 7000)

        cross_shop = self.client.post(
            '/api/stock-receipts/',
            {'items': [{'product': self.other_rice.id, 'quantity': 1000}]},
            format='json',
        )
        self.assertEqual(cross_shop.status_code, status.HTTP_400_BAD_REQUEST)

    def test_create_product_ignores_supplied_shop_and_validates_fields(self):
        self.authenticate_jwt(self.owner)
        created = self.client.post(
            '/api/products/',
            {
                'shop': self.other_shop.id,
                'sku': '  DAL-01  ',
                'name': '  Toor Dal  ',
                'unit': Product.Unit.KG,
                'price_paise': 14000,
                'stock': 2000,
            },
            format='json',
        )
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        self.assertEqual(created.data['shop'], self.shop.id)
        self.assertEqual(created.data['sku'], 'DAL-01')
        self.assertEqual(created.data['name'], 'Toor Dal')

        duplicate = self.client.post(
            '/api/products/',
            {
                'sku': 'RICE-01',
                'name': 'Duplicate Rice',
                'unit': Product.Unit.KG,
                'price_paise': 7000,
            },
            format='json',
        )
        self.assertEqual(duplicate.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('sku', duplicate.data)

        zero_price = self.client.post(
            '/api/products/',
            {
                'sku': 'SALT-01',
                'name': 'Salt',
                'unit': Product.Unit.KG,
                'price_paise': 0,
            },
            format='json',
        )
        self.assertEqual(zero_price.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('price_paise', zero_price.data)

        self.authenticate_jwt(self.other_owner)
        same_sku_other_shop = self.client.post(
            '/api/products/',
            {
                'sku': 'DAL-01',
                'name': 'Toor Dal',
                'unit': Product.Unit.KG,
                'price_paise': 15000,
            },
            format='json',
        )
        self.assertEqual(same_sku_other_shop.status_code, status.HTTP_201_CREATED)
        self.assertEqual(same_sku_other_shop.data['shop'], self.other_shop.id)

    def test_user_without_shop_gets_empty_list_and_clean_create_error(self):
        no_shop_user = get_user_model().objects.create_user(username='no-shop')
        self.authenticate_jwt(no_shop_user)

        listing = self.client.get('/api/products/')
        self.assertEqual(listing.status_code, status.HTTP_200_OK)
        self.assertEqual(listing.data['results'], [])

        created = self.client.post(
            '/api/products/',
            {
                'sku': 'TEA-01',
                'name': 'Tea',
                'unit': Product.Unit.PIECE,
                'price_paise': 5000,
            },
            format='json',
        )
        self.assertEqual(created.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('shop', created.data)

    def test_cannot_access_modify_or_delete_another_shops_product(self):
        self.authenticate_jwt(self.owner)
        url = f'/api/products/{self.other_rice.id}/'
        self.assertEqual(self.client.get(url).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(
            self.client.patch(url, {'price_paise': 1}, format='json').status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(self.client.delete(url).status_code, status.HTTP_404_NOT_FOUND)
        self.other_rice.refresh_from_db()
        self.assertEqual(self.other_rice.price_paise, 12000)

    def test_owner_can_retrieve_update_and_delete_own_product(self):
        self.authenticate_jwt(self.owner)
        url = f'/api/products/{self.rice.id}/'

        detail = self.client.get(url)
        self.assertEqual(detail.status_code, status.HTTP_200_OK)
        self.assertEqual(detail.data['sku'], 'RICE-01')

        updated = self.client.patch(
            url, {'price_paise': 6500, 'shop': self.other_shop.id}, format='json'
        )
        self.assertEqual(updated.status_code, status.HTTP_200_OK)
        self.assertEqual(updated.data['price_paise'], 6500)
        self.assertEqual(updated.data['shop'], self.shop.id)

        deleted = self.client.delete(url)
        self.assertEqual(deleted.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Product.objects.filter(pk=self.rice.id).exists())

    def test_session_authentication_still_works(self):
        self.client.force_login(self.owner)
        response = self.client.get('/api/products/')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 2)
