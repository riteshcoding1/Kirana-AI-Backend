from django.db.models import F
from rest_framework import mixins, permissions, viewsets
from rest_framework.exceptions import ValidationError

from .models import Product, Shop, StockReceipt
from .serializers import ProductSerializer, StockReceiptSerializer


class ProductViewSet(viewsets.ModelViewSet):
    serializer_class = ProductSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        queryset = Product.objects.for_owner(self.request.user).select_related('shop')
        search = self.request.query_params.get('search', '')
        if search:
            queryset = queryset.search(search)
        unit = self.request.query_params.get('unit', '').strip()
        if unit in Product.Unit.values:
            queryset = queryset.filter(unit=unit)
        low_stock = self.request.query_params.get('low_stock', '').lower()
        if low_stock in ('1', 'true', 'yes'):
            queryset = queryset.filter(stock__lte=F('low_stock_threshold'))
        return queryset

    def perform_create(self, serializer):
        shop = Shop.objects.filter(owner=self.request.user).first()
        if shop is None:
            raise ValidationError(
                {'shop': 'Create a shop for this user before adding products.'}
            )
        serializer.save(shop=shop)


class StockReceiptViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = StockReceiptSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return (
            StockReceipt.objects.filter(shop__owner=self.request.user)
            .select_related('shop')
            .prefetch_related('items__product')
        )
