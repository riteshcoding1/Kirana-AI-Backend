from rest_framework import serializers

from inventory.models import Shop

from .models import Bill, BillItem, Customer, KhataEntry, Payment, PaymentIntent
from .services import BillingError, create_bill, format_paise, record_payment


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = (
            'id',
            'name',
            'phone',
            'email',
            'credit_limit_paise',
            'outstanding_paise',
            'notes',
            'created_at',
        )
        read_only_fields = ('id', 'outstanding_paise', 'created_at')

    def validate_name(self, value):
        name = value.strip()
        if not name:
            raise serializers.ValidationError('Customer name cannot be blank.')
        return name

    def validate_phone(self, value):
        return value.strip()

    def validate(self, attrs):
        request = self.context.get('request')
        if request is None:
            return attrs
        if self.instance is not None:
            shop = self.instance.shop
        else:
            shop = Shop.objects.filter(owner=request.user).first()
            if shop is None:
                raise serializers.ValidationError({'shop': 'Create a shop before adding customers.'})
        phone = attrs.get('phone', self.instance.phone if self.instance else '')
        if phone:
            qs = Customer.objects.filter(shop=shop, phone=phone)
            if self.instance is not None:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError(
                    {'phone': 'A customer with this phone number already exists in your shop.'}
                )
        return attrs


class BillItemInputSerializer(serializers.Serializer):
    product = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1)


class BillItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = BillItem
        fields = (
            'id',
            'product',
            'product_name',
            'sku',
            'unit',
            'unit_price_paise',
            'quantity',
            'line_total_paise',
        )


class BillSerializer(serializers.ModelSerializer):
    items = BillItemSerializer(many=True, read_only=True)
    line_items = BillItemInputSerializer(many=True, write_only=True)
    customer_name = serializers.CharField(source='customer.name', read_only=True, default=None)

    class Meta:
        model = Bill
        fields = (
            'id',
            'bill_number',
            'customer',
            'customer_name',
            'payment_mode',
            'total_paise',
            'paid_paise',
            'due_paise',
            'due_date',
            'notes',
            'client_request_id',
            'created_at',
            'items',
            'line_items',
        )
        read_only_fields = ('id', 'bill_number', 'total_paise', 'due_paise', 'created_at', 'items')
        extra_kwargs = {
            'paid_paise': {'required': False, 'allow_null': True},
            'due_date': {'required': False, 'allow_null': True},
        }

    def create(self, validated_data):
        line_items = validated_data.pop('line_items')
        request = self.context['request']
        shop = Shop.objects.filter(owner=request.user).first()
        if shop is None:
            raise serializers.ValidationError({'shop': 'Create a shop before creating bills.'})
        try:
            return create_bill(
                shop=shop,
                items=line_items,
                payment_mode=validated_data['payment_mode'],
                customer=validated_data.get('customer'),
                paid_paise=validated_data.get('paid_paise'),
                due_date=validated_data.get('due_date'),
                notes=validated_data.get('notes', ''),
                client_request_id=validated_data.get('client_request_id', ''),
                created_by=request.user,
            )
        except BillingError as exc:
            err = serializers.ValidationError({'detail': str(exc)})
            err.status_code = exc.status_code
            raise err


class PaymentPreviewSerializer(serializers.Serializer):
    customer = serializers.IntegerField()
    amount_paise = serializers.IntegerField(min_value=1)
    idempotency_key = serializers.CharField(max_length=64, required=False, allow_blank=True)


class PaymentSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source='customer.name', read_only=True)
    formatted_amount = serializers.SerializerMethodField()

    class Meta:
        model = Payment
        fields = (
            'id',
            'receipt_number',
            'customer',
            'customer_name',
            'amount_paise',
            'formatted_amount',
            'method',
            'reference',
            'idempotency_key',
            'balance_before_paise',
            'balance_after_paise',
            'notes',
            'created_at',
        )
        read_only_fields = (
            'id',
            'receipt_number',
            'balance_before_paise',
            'balance_after_paise',
            'created_at',
        )

    def get_formatted_amount(self, obj):
        return format_paise(obj.amount_paise)

    def create(self, validated_data):
        request = self.context['request']
        shop = Shop.objects.filter(owner=request.user).first()
        if shop is None:
            raise serializers.ValidationError({'shop': 'Create a shop before recording payments.'})
        try:
            return record_payment(
                shop=shop,
                customer=validated_data['customer'],
                amount_paise=validated_data['amount_paise'],
                method=validated_data.get('method', Payment.Method.CASH),
                reference=validated_data.get('reference', ''),
                idempotency_key=validated_data.get('idempotency_key', ''),
                notes=validated_data.get('notes', ''),
                created_by=request.user,
            )
        except BillingError as exc:
            err = serializers.ValidationError({'detail': str(exc)})
            err.status_code = exc.status_code
            raise err


class KhataEntrySerializer(serializers.ModelSerializer):
    bill_number = serializers.CharField(source='bill.bill_number', read_only=True, default=None)
    receipt_number = serializers.CharField(source='payment.receipt_number', read_only=True, default=None)

    class Meta:
        model = KhataEntry
        fields = (
            'id',
            'entry_type',
            'amount_paise',
            'balance_after_paise',
            'bill_number',
            'receipt_number',
            'description',
            'created_at',
        )


class PaymentIntentSerializer(serializers.ModelSerializer):
    class Meta:
        model = PaymentIntent
        fields = (
            'id',
            'customer',
            'provider',
            'external_order_id',
            'external_payment_id',
            'amount_paise',
            'status',
            'payment',
            'created_at',
            'updated_at',
        )
        read_only_fields = ('id', 'external_payment_id', 'status', 'payment', 'created_at', 'updated_at')
        extra_kwargs = {
            'amount_paise': {'min_value': 1},
        }
