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
    objects = ProductQuerySet.as_manager()

    class Meta:
        ordering = ['name', 'sku']
        constraints = [
            models.UniqueConstraint(fields=['shop', 'sku'], name='unique_shop_sku'),
            models.CheckConstraint(condition=Q(price_paise__gt=0), name='positive_price'),
        ]

    def __str__(self):
        return self.name
