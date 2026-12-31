from rest_framework import mixins, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from billing.models import Customer
from billing.services import get_overdue_customers
from inventory.models import Shop

from .models import PaymentReminder
from .serializers import PaymentReminderSerializer
from .services import create_reminder, dispatch_reminder


class PaymentReminderViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    serializer_class = PaymentReminderSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return PaymentReminder.objects.filter(shop__owner=self.request.user).select_related(
            'shop', 'customer'
        )

    @action(detail=True, methods=['post'])
    def send(self, request, pk=None):
        reminder = self.get_object()
        reminder, sent = dispatch_reminder(reminder)
        data = PaymentReminderSerializer(reminder).data
        code = status.HTTP_200_OK if sent else status.HTTP_202_ACCEPTED
        return Response(data, status=code)

    @action(detail=False, methods=['post'], url_path='draft-overdue')
    def draft_overdue(self, request):
        shop = Shop.objects.filter(owner=request.user).first()
        if shop is None:
            return Response(
                {'detail': 'Create a shop before drafting reminders.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        channel = request.data.get('channel', PaymentReminder.Channel.WHATSAPP)
        if channel not in PaymentReminder.Channel.values:
            return Response({'detail': 'Invalid channel.'}, status=status.HTTP_400_BAD_REQUEST)
        created = []
        for item in get_overdue_customers(shop):
            customer = Customer.objects.get(pk=item['customer_id'], shop=shop)
            created.append(
                create_reminder(
                    shop=shop,
                    customer=customer,
                    channel=channel,
                    oldest_due_date=item['oldest_due_date'],
                )
            )
        return Response(PaymentReminderSerializer(created, many=True).data, status=status.HTTP_201_CREATED)
