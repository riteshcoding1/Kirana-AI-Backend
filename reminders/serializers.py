from rest_framework import serializers

from billing.models import Customer
from inventory.models import Shop

from .models import PaymentReminder
from .services import create_reminder


class PaymentReminderSerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source='customer.name', read_only=True)
    outstanding_paise = serializers.IntegerField(source='customer.outstanding_paise', read_only=True)

    class Meta:
        model = PaymentReminder
        fields = (
            'id',
            'customer',
            'customer_name',
            'outstanding_paise',
            'channel',
            'message',
            'status',
            'whatsapp_url',
            'error_message',
            'sent_at',
            'created_at',
        )
        read_only_fields = ('id', 'status', 'whatsapp_url', 'error_message', 'sent_at', 'created_at')
        extra_kwargs = {
            'message': {'required': False, 'allow_blank': True},
        }

    def create(self, validated_data):
        request = self.context['request']
        shop = Shop.objects.filter(owner=request.user).first()
        if shop is None:
            raise serializers.ValidationError({'shop': 'Create a shop before creating reminders.'})
        customer = validated_data['customer']
        if customer.shop_id != shop.id:
            raise serializers.ValidationError({'customer': 'Customer must belong to your shop.'})
        return create_reminder(
            shop=shop,
            customer=customer,
            channel=validated_data.get('channel', PaymentReminder.Channel.WHATSAPP),
            message=validated_data.get('message', ''),
        )
