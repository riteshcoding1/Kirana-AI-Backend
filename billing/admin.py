from django.contrib import admin

from .models import Bill, BillItem, Customer, KhataEntry, Payment, PaymentIntent


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ('name', 'phone', 'shop', 'outstanding_paise', 'credit_limit_paise')
    list_filter = ('shop',)
    search_fields = ('name', 'phone')


class BillItemInline(admin.TabularInline):
    model = BillItem
    extra = 0


@admin.register(Bill)
class BillAdmin(admin.ModelAdmin):
    list_display = ('bill_number', 'shop', 'customer', 'payment_mode', 'total_paise', 'paid_paise', 'due_paise', 'created_at')
    list_filter = ('shop', 'payment_mode')
    search_fields = ('bill_number', 'customer__name')
    inlines = [BillItemInline]


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ('receipt_number', 'shop', 'customer', 'amount_paise', 'method', 'created_at')
    list_filter = ('shop', 'method')
    search_fields = ('receipt_number', 'customer__name', 'reference')


@admin.register(KhataEntry)
class KhataEntryAdmin(admin.ModelAdmin):
    list_display = ('customer', 'entry_type', 'amount_paise', 'balance_after_paise', 'created_at')
    list_filter = ('shop', 'entry_type')


@admin.register(PaymentIntent)
class PaymentIntentAdmin(admin.ModelAdmin):
    list_display = ('external_order_id', 'shop', 'customer', 'amount_paise', 'provider', 'status', 'created_at')
    list_filter = ('shop', 'provider', 'status')
