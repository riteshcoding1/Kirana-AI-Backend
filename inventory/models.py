from django.conf import settings
from django.db import models
from django.db.models import Q


class Shop(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    name = models.CharField(max_length=100)

    def __str__(self):
        return self.name


class ProductQuerySet(models.QuerySet):
    def for_owner(self, owner):
        return self.filter(shop__owner=owner)

    def search(self, term):
        term = term.strip()
        if not term:
            return self
        return self.filter(Q(sku__icontains=term) | Q(name__icontains=term))


class Product(models.Model):
    class Unit(models.TextChoices):
        PIECE = 'pc', 'Piece or packet'
        KG = 'kg', 'Kilogram'
        LITRE = 'L', 'Litre'

    shop = models.ForeignKey(Shop, on_delete=models.PROTECT)
    sku = models.CharField(max_length=40)
    name = models.CharField(max_length=140)
    unit = models.CharField(max_length=2, choices=Unit.choices)
    price_paise = models.PositiveBigIntegerField()
    # Stock is stored in pieces, grams or millilitres.
    stock = models.PositiveBigIntegerField(default=0)
    low_stock_threshold = models.PositiveBigIntegerField(default=0)
    objects = ProductQuerySet.as_manager()

    class Meta:
        ordering = ['name', 'sku']
        constraints = [
            models.UniqueConstraint(fields=['shop', 'sku'], name='unique_shop_sku'),
            models.CheckConstraint(condition=Q(price_paise__gt=0), name='positive_price'),
        ]

    @property
    def is_low_stock(self):
        return self.stock <= self.low_stock_threshold

    def __str__(self):
        return self.name


class StockReceipt(models.Model):
    shop = models.ForeignKey(Shop, on_delete=models.PROTECT, related_name='stock_receipts')
    reference = models.CharField(max_length=60, blank=True)
    supplier_name = models.CharField(max_length=120, blank=True)
    notes = models.CharField(max_length=255, blank=True)
    total_cost_paise = models.PositiveBigIntegerField(default=0)
    client_request_id = models.CharField(max_length=64, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['shop', 'client_request_id'],
                condition=~Q(client_request_id=''),
                name='unique_stock_receipt_request_per_shop',
            ),
        ]

    def __str__(self):
        return self.reference or f'Receipt #{self.pk}'


class StockReceiptItem(models.Model):
    receipt = models.ForeignKey(StockReceipt, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='stock_receipt_items')
    quantity = models.PositiveBigIntegerField()
    unit_cost_paise = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name='positive_receipt_quantity'),
        ]

    def __str__(self):
        return f'{self.product.name} (+{self.quantity})'
