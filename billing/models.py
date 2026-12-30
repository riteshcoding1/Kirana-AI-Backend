from django.conf import settings
from django.db import models
from django.db.models import Q

from inventory.models import Product, Shop


class Customer(models.Model):
    shop = models.ForeignKey(Shop, on_delete=models.PROTECT, related_name='customers')
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    credit_limit_paise = models.PositiveBigIntegerField(default=0)
    outstanding_paise = models.PositiveBigIntegerField(default=0)
    notes = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['shop', 'phone'],
                condition=~Q(phone=''),
                name='unique_customer_phone_per_shop',
            ),
        ]

    def __str__(self):
        return self.name


class Bill(models.Model):
    class PaymentMode(models.TextChoices):
        CASH = 'cash', 'Cash'
        CREDIT = 'credit', 'Credit'
        PARTIAL = 'partial', 'Partial'

    shop = models.ForeignKey(Shop, on_delete=models.PROTECT, related_name='bills')
    bill_number = models.CharField(max_length=32)
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, null=True, blank=True, related_name='bills'
    )
    payment_mode = models.CharField(max_length=10, choices=PaymentMode.choices)
    total_paise = models.PositiveBigIntegerField()
    paid_paise = models.PositiveBigIntegerField()
    due_paise = models.PositiveBigIntegerField()
    due_date = models.DateField(null=True, blank=True)
    notes = models.CharField(max_length=255, blank=True)
    client_request_id = models.CharField(max_length=64, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [
            models.UniqueConstraint(fields=['shop', 'bill_number'], name='unique_bill_number_per_shop'),
            models.UniqueConstraint(
                fields=['shop', 'client_request_id'],
                condition=~Q(client_request_id=''),
                name='unique_bill_request_per_shop',
            ),
            models.CheckConstraint(
                condition=Q(total_paise__gt=0),
                name='positive_bill_total',
            ),
            models.CheckConstraint(
                condition=Q(paid_paise__lte=models.F('total_paise')),
                name='bill_paid_not_above_total',
            ),
        ]

    def __str__(self):
        return self.bill_number


class BillItem(models.Model):
    bill = models.ForeignKey(Bill, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='bill_items')
    product_name = models.CharField(max_length=140)
    sku = models.CharField(max_length=40)
    unit = models.CharField(max_length=2, choices=Product.Unit.choices)
    unit_price_paise = models.PositiveBigIntegerField()
    quantity = models.PositiveBigIntegerField()
    line_total_paise = models.PositiveBigIntegerField()

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(quantity__gt=0), name='positive_bill_item_quantity'),
        ]

    def __str__(self):
        return f'{self.product_name} ({self.quantity})'


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH = 'cash', 'Cash'
        UPI = 'upi', 'UPI'
        BANK = 'bank', 'Bank transfer'
        OTHER = 'other', 'Other'

    shop = models.ForeignKey(Shop, on_delete=models.PROTECT, related_name='payments')
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name='payments')
    receipt_number = models.CharField(max_length=32)
    amount_paise = models.PositiveBigIntegerField()
    method = models.CharField(max_length=10, choices=Method.choices, default=Method.CASH)
    reference = models.CharField(max_length=100, blank=True)
    idempotency_key = models.CharField(max_length=64, blank=True)
    balance_before_paise = models.PositiveBigIntegerField()
    balance_after_paise = models.PositiveBigIntegerField()
    notes = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['shop', 'receipt_number'], name='unique_payment_receipt_per_shop'
            ),
            models.UniqueConstraint(
                fields=['shop', 'idempotency_key'],
                condition=~Q(idempotency_key=''),
                name='unique_payment_idempotency_per_shop',
            ),
            models.CheckConstraint(condition=Q(amount_paise__gt=0), name='positive_payment_amount'),
        ]

    def __str__(self):
        return self.receipt_number


class KhataEntry(models.Model):
    class EntryType(models.TextChoices):
        DEBIT = 'debit', 'Credit sale (udhari)'
        CREDIT = 'credit', 'Repayment (paisa mila)'

    shop = models.ForeignKey(Shop, on_delete=models.PROTECT, related_name='khata_entries')
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name='khata_entries')
    entry_type = models.CharField(max_length=10, choices=EntryType.choices)
    amount_paise = models.PositiveBigIntegerField()
    balance_after_paise = models.PositiveBigIntegerField()
    bill = models.ForeignKey(Bill, on_delete=models.PROTECT, null=True, blank=True, related_name='khata_entries')
    payment = models.ForeignKey(
        Payment, on_delete=models.PROTECT, null=True, blank=True, related_name='khata_entries'
    )
    description = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']

    def __str__(self):
        return f'{self.customer.name}: {self.entry_type} {self.amount_paise}'


class PaymentIntent(models.Model):
    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        CAPTURED = 'captured', 'Captured'
        FAILED = 'failed', 'Failed'
        RECONCILED = 'reconciled', 'Reconciled'

    shop = models.ForeignKey(Shop, on_delete=models.PROTECT, related_name='payment_intents')
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name='payment_intents')
    provider = models.CharField(max_length=40, default='upi_manual')
    external_order_id = models.CharField(max_length=100, unique=True)
    external_payment_id = models.CharField(max_length=100, blank=True)
    amount_paise = models.PositiveBigIntegerField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    payment = models.OneToOneField(
        Payment, on_delete=models.SET_NULL, null=True, blank=True, related_name='payment_intent'
    )
    raw_metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [
            models.CheckConstraint(condition=Q(amount_paise__gt=0), name='positive_intent_amount'),
        ]

    def __str__(self):
        return f'{self.external_order_id} ({self.status})'
