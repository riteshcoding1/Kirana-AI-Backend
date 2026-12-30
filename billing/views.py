from django.db.models import Q
from rest_framework import mixins, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from inventory.models import Shop

from .models import Bill, Customer, KhataEntry, Payment, PaymentIntent
from .serializers import (
    BillSerializer,
    CustomerSerializer,
    KhataEntrySerializer,
    PaymentIntentSerializer,
    PaymentPreviewSerializer,
    PaymentSerializer,
)
from .services import (
    BillingError,
    format_paise,
    get_dashboard_summary,
    get_overdue_customers,
    preview_payment,
    reconcile_payment_intent,
    verify_webhook_signature,
)


def _get_user_shop(user):
    return Shop.objects.filter(owner=user).first()


class CustomerViewSet(viewsets.ModelViewSet):
    serializer_class = CustomerSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        queryset = Customer.objects.filter(shop__owner=self.request.user)
        search = self.request.query_params.get('search', '').strip()
        if search:
            queryset = queryset.filter(Q(name__icontains=search) | Q(phone__icontains=search))
        has_due = self.request.query_params.get('has_due', '').lower()
        if has_due in ('1', 'true', 'yes'):
            queryset = queryset.filter(outstanding_paise__gt=0)
        return queryset

    def perform_create(self, serializer):
        shop = _get_user_shop(self.request.user)
        if shop is None:
            raise ValidationError({'shop': 'Create a shop before adding customers.'})
        serializer.save(shop=shop)

    @action(detail=True, methods=['get'])
    def khata(self, request, pk=None):
        customer = self.get_object()
        entries = KhataEntry.objects.filter(shop=customer.shop, customer=customer).select_related(
            'bill', 'payment'
        )
        page = self.paginate_queryset(entries)
        if page is not None:
            serializer = KhataEntrySerializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        return Response(KhataEntrySerializer(entries, many=True).data)

    @action(detail=False, methods=['get'])
    def overdue(self, request):
        shop = _get_user_shop(request.user)
        if shop is None:
            return Response([])
        overdue = get_overdue_customers(shop)
        for item in overdue:
            item['oldest_due_date'] = item['oldest_due_date'].isoformat()
            item['formatted_outstanding'] = format_paise(item['outstanding_paise'])
        return Response(overdue)


class BillViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = BillSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        queryset = (
            Bill.objects.filter(shop__owner=self.request.user)
            .select_related('shop', 'customer')
            .prefetch_related('items')
        )
        payment_mode = self.request.query_params.get('payment_mode', '').strip()
        if payment_mode in Bill.PaymentMode.values:
            queryset = queryset.filter(payment_mode=payment_mode)
        customer_id = self.request.query_params.get('customer', '').strip()
        if customer_id.isdigit():
            queryset = queryset.filter(customer_id=int(customer_id))
        return queryset

    @action(detail=True, methods=['get'])
    def receipt(self, request, pk=None):
        bill = self.get_object()
        return Response(
            {
                'shop_name': bill.shop.name,
                'bill_number': bill.bill_number,
                'date': bill.created_at.isoformat(),
                'customer': bill.customer.name if bill.customer else 'Walk-in customer',
                'payment_mode': bill.payment_mode,
                'total_paise': bill.total_paise,
                'paid_paise': bill.paid_paise,
                'due_paise': bill.due_paise,
                'formatted_total': format_paise(bill.total_paise),
                'formatted_paid': format_paise(bill.paid_paise),
                'formatted_due': format_paise(bill.due_paise),
                'due_date': bill.due_date.isoformat() if bill.due_date else None,
                'items': [
                    {
                        'name': item.product_name,
                        'sku': item.sku,
                        'unit': item.unit,
                        'quantity': item.quantity,
                        'unit_price_paise': item.unit_price_paise,
                        'line_total_paise': item.line_total_paise,
                        'formatted_line_total': format_paise(item.line_total_paise),
                    }
                    for item in bill.items.all()
                ],
                'printable_url': f'/bills/{bill.id}/receipt/',
            }
        )


class PaymentViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = PaymentSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        queryset = Payment.objects.filter(shop__owner=self.request.user).select_related(
            'shop', 'customer'
        )
        customer_id = self.request.query_params.get('customer', '').strip()
        if customer_id.isdigit():
            queryset = queryset.filter(customer_id=int(customer_id))
        return queryset

    @action(detail=False, methods=['post'])
    def preview(self, request):
        shop = _get_user_shop(request.user)
        if shop is None:
            return Response(
                {'detail': 'Create a shop before previewing payments.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer = PaymentPreviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            data = preview_payment(
                shop=shop,
                customer=serializer.validated_data['customer'],
                amount_paise=serializer.validated_data['amount_paise'],
                idempotency_key=serializer.validated_data.get('idempotency_key', ''),
            )
        except BillingError as exc:
            return Response({'detail': str(exc)}, status=exc.status_code)
        data['formatted_current_balance'] = format_paise(data['current_balance_paise'])
        data['formatted_payment_amount'] = format_paise(data['payment_amount_paise'])
        data['formatted_balance_after'] = format_paise(data['balance_after_paise'])
        return Response(data)

    @action(detail=True, methods=['get'])
    def receipt(self, request, pk=None):
        payment = self.get_object()
        return Response(
            {
                'shop_name': payment.shop.name,
                'receipt_number': payment.receipt_number,
                'date': payment.created_at.isoformat(),
                'customer': payment.customer.name,
                'method': payment.method,
                'reference': payment.reference,
                'amount_paise': payment.amount_paise,
                'balance_before_paise': payment.balance_before_paise,
                'balance_after_paise': payment.balance_after_paise,
                'formatted_amount': format_paise(payment.amount_paise),
                'formatted_balance_before': format_paise(payment.balance_before_paise),
                'formatted_balance_after': format_paise(payment.balance_after_paise),
                'printable_url': f'/payments/{payment.id}/receipt/',
            }
        )


class PaymentIntentViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = PaymentIntentSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return PaymentIntent.objects.filter(shop__owner=self.request.user).select_related(
            'customer', 'payment'
        )

    def perform_create(self, serializer):
        shop = _get_user_shop(self.request.user)
        if shop is None:
            raise ValidationError({'shop': 'Create a shop before creating payment intents.'})
        customer = serializer.validated_data['customer']
        if customer.shop_id != shop.id:
            raise ValidationError({'customer': 'Customer must belong to your shop.'})
        serializer.save(shop=shop)


class PaymentWebhookView(APIView):
    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request):
        signature = request.headers.get('X-Kirana-Signature', '')
        try:
            valid = verify_webhook_signature(request.body, signature)
        except BillingError as exc:
            return Response({'detail': str(exc)}, status=exc.status_code)
        if not valid:
            return Response({'detail': 'Invalid webhook signature.'}, status=status.HTTP_403_FORBIDDEN)

        external_order_id = str(request.data.get('external_order_id', '')).strip()
        if not external_order_id:
            return Response(
                {'detail': 'external_order_id is required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        external_payment_id = str(request.data.get('external_payment_id', '')).strip()
        event_status = str(request.data.get('status', 'captured')).strip().lower()
        if event_status not in ('captured', 'failed'):
            return Response(
                {'detail': 'status must be captured or failed.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            intent = reconcile_payment_intent(
                external_order_id=external_order_id,
                external_payment_id=external_payment_id,
                event_status=event_status,
                metadata=dict(request.data),
            )
        except BillingError as exc:
            return Response({'detail': str(exc)}, status=exc.status_code)
        return Response(PaymentIntentSerializer(intent).data)


class DashboardSummaryView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request):
        shop = _get_user_shop(request.user)
        if shop is None:
            return Response(
                {
                    'today_sales_paise': 0,
                    'today_bills_count': 0,
                    'today_paid_on_bills_paise': 0,
                    'today_repayments_paise': 0,
                    'today_collected_paise': 0,
                    'pending_udhari_paise': 0,
                    'overdue_customers_count': 0,
                    'overdue_amount_paise': 0,
                    'low_stock_count': 0,
                    'low_stock_products': [],
                    'overdue_customers': [],
                }
            )
        return Response(get_dashboard_summary(shop))
