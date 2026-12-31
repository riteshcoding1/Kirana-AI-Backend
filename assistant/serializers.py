from rest_framework import serializers

from .models import ConversationMessage, PendingAction


class ConversationMessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ConversationMessage
        fields = ('id', 'role', 'text', 'intent', 'metadata', 'created_at')


class PendingActionSerializer(serializers.ModelSerializer):
    class Meta:
        model = PendingAction
        fields = ('id', 'action_type', 'summary', 'payload', 'status', 'result', 'created_at')
