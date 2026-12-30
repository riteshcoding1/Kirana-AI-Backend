from django.contrib import admin

from .models import Product, Shop, StockReceipt, StockReceiptItem


@admin.register(Shop)
class ShopAdmin(admin.ModelAdmin):
    list_display = ('name', 'owner')
    search_fields = ('name', 'owner__username')


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ('name', 'sku', 'shop', 'unit', 'price_paise', 'stock', 'low_stock_threshold')
    list_filter = ('shop', 'unit')
    search_fields = ('name', 'sku')
    list_select_related = ('shop',)


class StockReceiptItemInline(admin.TabularInline):
    model = StockReceiptItem
    extra = 0


@admin.register(StockReceipt)
class StockReceiptAdmin(admin.ModelAdmin):
    list_display = ('id', 'shop', 'supplier_name', 'reference', 'total_cost_paise', 'created_at')
    list_filter = ('shop',)
    search_fields = ('reference', 'supplier_name')
    inlines = [StockReceiptItemInline]
