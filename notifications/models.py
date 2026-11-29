from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q


DEFAULT_SALE_FOLLOWUP_TEMPLATE = (
    "{customer_name} عزیز، از خرید شما از {store_name} متشکریم."
)


class StoreSmsSettings(models.Model):
    store = models.OneToOneField(
        "stores.Store",
        on_delete=models.CASCADE,
        related_name="sms_settings",
    )
    sale_followup_enabled = models.BooleanField(default=False)
    sale_followup_delay_minutes = models.PositiveIntegerField(
        default=1440,
        validators=[
            MinValueValidator(5),
            MaxValueValidator(43200),
        ],
    )
    sale_followup_message_template = models.CharField(
        max_length=500,
        default=DEFAULT_SALE_FOLLOWUP_TEMPLATE,
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    sale_followup_delay_minutes__gte=5,
                    sale_followup_delay_minutes__lte=43200,
                ),
                name="sms_followup_delay_range",
            ),
        ]

    def __str__(self):
        return f"SMS settings: {self.store_id}"


class SmsCampaign(models.Model):
    class SelectionMode(models.TextChoices):
        SELECTED = "selected", "Selected customers"
        ALL_MATCHING = "all_matching", "All matching customers"

    store = models.ForeignKey(
        "stores.Store",
        on_delete=models.CASCADE,
        related_name="sms_campaigns",
    )
    created_by = models.ForeignKey(
        "users.User",
        on_delete=models.PROTECT,
        related_name="created_sms_campaigns",
    )
    selection_mode = models.CharField(
        max_length=20,
        choices=SelectionMode.choices,
    )
    filters = models.JSONField(default=dict)
    message_template = models.CharField(max_length=500)
    recipient_count = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"SMS campaign {self.id}:store={self.store_id}"


class SmsCampaignRecipient(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    campaign = models.ForeignKey(
        SmsCampaign,
        on_delete=models.CASCADE,
        related_name="recipients",
    )
    customer = models.ForeignKey(
        "customers.Customer",
        on_delete=models.SET_NULL,
        related_name="sms_campaign_recipients",
        null=True,
    )
    customer_name = models.CharField(max_length=255)
    phone_number = models.CharField(max_length=11)
    message = models.CharField(max_length=500)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
    )
    attempt_count = models.PositiveSmallIntegerField(default=0)
    last_error = models.TextField(blank=True)
    provider_message_id = models.CharField(max_length=100, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["campaign", "customer"],
                name="unique_sms_campaign_customer",
            ),
        ]
        indexes = [
            models.Index(
                fields=["status", "created_at"],
                name="sms_recipient_status_idx",
            ),
        ]

    def __str__(self):
        return f"Campaign {self.campaign_id}:{self.phone_number}:{self.status}"


class NotificationEvent(models.Model):
    class EventType(models.TextChoices):
        SALE_COMPLETED = "sale_completed", "Sale completed"
        SALE_FOLLOWUP_SMS = "sale_followup_sms", "Sale follow-up SMS"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        CANCELLED = "cancelled", "Cancelled"

    sale = models.ForeignKey(
        "sales.Sale",
        on_delete=models.CASCADE,
        related_name="notification_events",
    )
    event_type = models.CharField(max_length=32, choices=EventType.choices)
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PENDING,
    )
    payload = models.JSONField(default=dict)
    scheduled_for = models.DateTimeField(null=True, blank=True)
    provider_message_id = models.CharField(max_length=100, blank=True)
    attempt_count = models.PositiveSmallIntegerField(default=0)
    last_error = models.TextField(blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["event_type", "sale"],
                name="unique_notification_sale_type",
            ),
        ]
        indexes = [
            models.Index(
                fields=["status", "created_at"],
                name="notify_status_created_idx",
            ),
            models.Index(
                fields=["event_type", "status", "scheduled_for"],
                name="notify_sms_due_idx",
            ),
        ]

    def __str__(self):
        return f"{self.event_type}:sale={self.sale_id}:{self.status}"
