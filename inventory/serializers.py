from rest_framework import serializers

from .models import Product, Shop, StockReceipt, StockReceiptItem
from .services import StockReceiptError, create_stock_receipt


class ProductSerializer(serializers.ModelSerializer):
    is_low_stock = serializers.BooleanField(read_only=True)

    class Meta:
        model = Product
        fields = (
            'id',
            'shop',
            'sku',
            'name',
            'unit',
            'price_paise',
            'stock',
            'low_stock_threshold',
            'is_low_stock',
        )
        read_only_fields = ('id', 'shop', 'is_low_stock')
        extra_kwargs = {
            'price_paise': {'min_value': 1},
        }

    def validate_sku(self, value):
        sku = value.strip()
        if not sku:
            raise serializers.ValidationError('SKU cannot be blank.')
        return sku

    def validate_name(self, value):
        name = value.strip()
        if not name:
            raise serializers.ValidationError('Name cannot be blank.')
        return name

    def validate(self, attrs):
        request = self.context.get('request')
        if request is None:
            return attrs
        if self.instance is not None:
            shop = self.instance.shop
        else:
            shop = Shop.objects.filter(owner=request.user).first()
            if shop is None:
                raise serializers.ValidationError(
                    {'shop': 'Create a shop for this user before adding products.'}
                )
        sku = attrs.get('sku', self.instance.sku if self.instance is not None else None)
        if sku is not None:
            qs = Product.objects.filter(shop=shop, sku=sku)
            if self.instance is not None:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError(
                    {'sku': 'A product with this SKU already exists in your shop.'}
                )
        return attrs


class StockReceiptItemSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)
    product_sku = serializers.CharField(source='product.sku', read_only=True)
    unit = serializers.CharField(source='product.unit', read_only=True)

    class Meta:
        model = StockReceiptItem
        fields = ('id', 'product', 'product_name', 'product_sku', 'unit', 'quantity', 'unit_cost_paise')
        read_only_fields = ('id', 'product_name', 'product_sku', 'unit')
        extra_kwargs = {
            'quantity': {'min_value': 1},
            'unit_cost_paise': {'min_value': 0, 'required': False},
        }


class StockReceiptSerializer(serializers.ModelSerializer):
    items = StockReceiptItemSerializer(many=True)

    class Meta:
        model = StockReceipt
        fields = (
            'id',
            'reference',
            'supplier_name',
            'notes',
            'total_cost_paise',
            'client_request_id',
            'created_at',
            'items',
        )
        read_only_fields = ('id', 'total_cost_paise', 'created_at')

    def create(self, validated_data):
        items = validated_data.pop('items')
        request = self.context['request']
        shop = Shop.objects.filter(owner=request.user).first()
        if shop is None:
            raise serializers.ValidationError(
                {'shop': 'Create a shop for this user before recording stock receipts.'}
            )
        try:
            return create_stock_receipt(
                shop=shop,
                items=items,
                created_by=request.user,
                reference=validated_data.get('reference', ''),
                supplier_name=validated_data.get('supplier_name', ''),
                notes=validated_data.get('notes', ''),
                client_request_id=validated_data.get('client_request_id', ''),
            )
        except StockReceiptError as exc:
            raise serializers.ValidationError({'detail': str(exc)})
