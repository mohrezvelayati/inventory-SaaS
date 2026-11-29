from django.contrib import admin

from notifications.models import (
    NotificationEvent,
    SmsCampaign,
    SmsCampaignRecipient,
    StoreSmsSettings,
)


@admin.register(StoreSmsSettings)
class StoreSmsSettingsAdmin(admin.ModelAdmin):
    list_display = (
        "store",
        "sale_followup_enabled",
        "sale_followup_delay_minutes",
        "updated_at",
    )
    search_fields = ("store__name",)


@admin.register(SmsCampaign)
class SmsCampaignAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "store",
        "selection_mode",
        "recipient_count",
        "created_by",
        "created_at",
    )
    list_filter = ("selection_mode",)
    search_fields = ("store__name", "created_by__username")


@admin.register(SmsCampaignRecipient)
class SmsCampaignRecipientAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "campaign",
        "customer_name",
        "phone_number",
        "status",
        "attempt_count",
        "sent_at",
    )
    list_filter = ("status",)
    search_fields = ("customer_name", "phone_number")
    readonly_fields = ("created_at", "updated_at")


@admin.register(NotificationEvent)
class NotificationEventAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "event_type",
        "sale",
        "status",
        "attempt_count",
        "scheduled_for",
        "created_at",
        "sent_at",
    )
    list_filter = (
        "event_type",
        "status",
    )
    search_fields = (
        "sale__id",
        "sale__store__name",
    )
    readonly_fields = (
        "created_at",
        "updated_at",
    )
