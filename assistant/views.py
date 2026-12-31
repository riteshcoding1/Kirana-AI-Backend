from django.conf import settings
from rest_framework import generics, permissions, status
from rest_framework.response import Response
from rest_framework.views import APIView

from inventory.models import Shop

from .models import ConversationMessage, PendingAction
from .serializers import ConversationMessageSerializer, PendingActionSerializer
from .services import (
    active_ai_mode,
    confirm_pending_action,
    draft_invoice_scan,
    process_message,
)


def _get_shop(user):
    return Shop.objects.filter(owner=user).first()


class AssistantMessageView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        shop = _get_shop(request.user)
        if shop is None:
            return Response(
                {'detail': 'Create a shop before using the AI assistant.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        text = str(request.data.get('text', '')).strip()
        if not text:
            return Response({'detail': 'text is required.'}, status=status.HTTP_400_BAD_REQUEST)
        outcome = process_message(shop=shop, user=request.user, text=text)
        return Response(
            {
                'mode': outcome['mode'],
                'intent': outcome['intent'],
                'reply': outcome['reply'],
                'message_id': outcome['message_id'],
                'data_card': outcome['data_card'],
                'pending_action': (
                    PendingActionSerializer(outcome['pending_action']).data
                    if outcome['pending_action']
                    else None
                ),
            }
        )


class AssistantHistoryView(generics.ListAPIView):
    serializer_class = ConversationMessageSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return ConversationMessage.objects.filter(shop__owner=self.request.user)


class PendingActionConfirmView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        action = PendingAction.objects.filter(shop__owner=request.user, pk=pk).first()
        if action is None:
            return Response({'detail': 'Action not found.'}, status=status.HTTP_404_NOT_FOUND)
        try:
            action = confirm_pending_action(action, request.user)
        except ValueError as exc:
            return Response({'detail': str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        return Response(PendingActionSerializer(action).data)


class PendingActionCancelView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request, pk):
        action = PendingAction.objects.filter(shop__owner=request.user, pk=pk).first()
        if action is None:
            return Response({'detail': 'Action not found.'}, status=status.HTTP_404_NOT_FOUND)
        if action.status != PendingAction.Status.PENDING:
            return Response(
                {'detail': f'Action is already {action.status}.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        action.status = PendingAction.Status.CANCELLED
        action.save(update_fields=['status', 'updated_at'])
        return Response(PendingActionSerializer(action).data)


class InvoiceScanView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        shop = _get_shop(request.user)
        if shop is None:
            return Response(
                {'detail': 'Create a shop before scanning invoices.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        invoice_text = str(request.data.get('text', '')).strip()
        if not invoice_text:
            if not getattr(settings, 'GEMINI_API_KEY', ''):
                return Response(
                    {
                        'detail': (
                            'Provide extracted invoice line-item text, or configure GEMINI_API_KEY '
                            'for image OCR.'
                        ),
                        'mode': active_ai_mode(),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )
            return Response(
                {'detail': 'Image OCR adapter requires text or a live Gemini client worker.'},
                status=status.HTTP_501_NOT_IMPLEMENTED,
            )

        action, unmatched = draft_invoice_scan(
            shop=shop,
            user=request.user,
            text=invoice_text,
            supplier_name=str(request.data.get('supplier_name', '')),
            reference=str(request.data.get('reference', '')),
        )
        if action is None:
            return Response(
                {
                    'detail': 'No matching shop products found in the invoice text.',
                    'unmatched_lines': unmatched,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            {
                'mode': active_ai_mode(),
                'pending_action': PendingActionSerializer(action).data,
                'unmatched_lines': unmatched,
            },
            status=status.HTTP_201_CREATED,
        )
