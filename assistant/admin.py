from django.contrib import admin

from .models import ConversationMessage, PendingAction


@admin.register(ConversationMessage)
class ConversationMessageAdmin(admin.ModelAdmin):
    list_display = ('shop', 'role', 'intent', 'created_at')
    list_filter = ('shop', 'role', 'intent')


@admin.register(PendingAction)
class PendingActionAdmin(admin.ModelAdmin):
    list_display = ('shop', 'action_type', 'status', 'summary', 'created_at')
    list_filter = ('shop', 'action_type', 'status')
