from django.contrib import admin

from .models import Product, Shop


@admin.register(Shop)
class ShopAdmin(admin.ModelAdmin):
    list_display = ('name', 'owner')
    search_fields = ('name', 'owner__username')


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('name', 'sku', 'shop', 'unit', 'price_paise', 'stock')
    list_filter = ('shop', 'unit')
    search_fields = ('name', 'sku')
    list_select_related = ('shop',)
