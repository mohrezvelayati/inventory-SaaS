from datetime import timedelta
from string import Formatter

from django.conf import settings
from django.db import transaction
from django.db.models import Max, Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from customers.models import Customer
from notifications.email import send_sale_completed_email
from notifications.models import (
    NotificationEvent,
    SmsCampaign,
    SmsCampaignRecipient,
    StoreSmsSettings,
)
from notifications.sms import send_customer_sms
from sales.models import Sale


SMS_TEMPLATE_VARIABLES = {
    "customer_name",
    "store_name",
    "sale_number",
    "total_amount",
    "purchase_date",
}
CAMPAIGN_SMS_TEMPLATE_VARIABLES = {
    "customer_name",
    "store_name",
}


def validate_sms_template(message_template, *, allowed_variables=None):
    allowed_variables = allowed_variables or SMS_TEMPLATE_VARIABLES
    message_template = message_template.strip()
    if not message_template:
        raise ValueError("SMS message template cannot be empty.")

    try:
        parsed_parts = list(Formatter().parse(message_template))
    except ValueError as error:
        raise ValueError("SMS message template has invalid braces.") from error

    for _, field_name, format_spec, conversion in parsed_parts:
        if field_name is None:
            continue
        if field_name not in allowed_variables:
            raise ValueError(
                f"Unknown SMS template variable: {field_name}."
            )
        if format_spec or conversion:
            raise ValueError(
                "SMS template variables cannot use formatting options."
            )

    return message_template


def render_sms_template(
    *,
    message_template,
    context,
    allowed_variables=None,
):
    message_template = validate_sms_template(
        message_template,
        allowed_variables=allowed_variables,
    )
    return message_template.format_map(context)


def get_sms_audience_queryset(*, store, filters):
    customers = Customer.objects.filter(
        store_id=store.id,
    )

    search = filters.get("search", "").strip()
    if search:
        customers = customers.filter(
            Q(full_name__icontains=search)
            | Q(phone_number__icontains=search)
        )

    if filters.get("gender"):
        customers = customers.filter(gender=filters["gender"])
    if filters.get("age_min") is not None:
        customers = customers.filter(age__gte=filters["age_min"])
    if filters.get("age_max") is not None:
        customers = customers.filter(age__lte=filters["age_max"])

    purchase_filters = {
        "sales__status": Sale.StatusChoices.COMPLETED,
    }
    if filters.get("purchased_from") is not None:
        purchase_filters["sales__completed_at__date__gte"] = filters[
            "purchased_from"
        ]
    if filters.get("purchased_to") is not None:
        purchase_filters["sales__completed_at__date__lte"] = filters[
            "purchased_to"
        ]

    if len(purchase_filters) > 1:
        customers = customers.filter(**purchase_filters)

    return (
        customers
        .annotate(
            last_purchase_at=Max(
                "sales__completed_at",
                filter=Q(sales__status=Sale.StatusChoices.COMPLETED),
            )
        )
        .distinct()
        .order_by("id")
    )


@transaction.atomic
def create_sms_campaign(
    *,
    store,
    user,
    selection_mode,
    message_template,
    filters,
    customer_ids,
):
    if selection_mode == SmsCampaign.SelectionMode.SELECTED:
        unique_customer_ids = list(dict.fromkeys(customer_ids))
        if not unique_customer_ids:
            raise ValidationError({
                "customer_ids": "Select at least one customer."
            })
        customers = list(
            get_sms_audience_queryset(store=store, filters={})
            .filter(id__in=unique_customer_ids)
        )
        if len(customers) != len(unique_customer_ids):
            raise ValidationError({
                "customer_ids": (
                    "One or more customers are unavailable."
                )
            })
        stored_filters = {}
    else:
        customers = list(
            get_sms_audience_queryset(store=store, filters=filters)[
                :settings.SMS_CAMPAIGN_MAX_RECIPIENTS + 1
            ]
        )
        stored_filters = {
            key: value.isoformat() if hasattr(value, "isoformat") else value
            for key, value in filters.items()
            if value not in (None, "")
        }

    if not customers:
        raise ValidationError({
            "recipients": "No customers match this selection."
        })

    if len(customers) > settings.SMS_CAMPAIGN_MAX_RECIPIENTS:
        raise ValidationError({
            "recipients": (
                "This campaign exceeds the maximum of "
                f"{settings.SMS_CAMPAIGN_MAX_RECIPIENTS} recipients."
            )
        })

    rendered_messages = []
    for customer in customers:
        message = render_sms_template(
            message_template=message_template,
            context={
                "customer_name": customer.full_name,
                "store_name": store.name,
            },
            allowed_variables=CAMPAIGN_SMS_TEMPLATE_VARIABLES,
        )
        if len(message) > 500:
            raise ValidationError({
                "message_template": (
                    "The rendered message cannot exceed 500 characters."
                )
            })
        rendered_messages.append((customer, message))

    campaign = SmsCampaign.objects.create(
        store=store,
        created_by=user,
        selection_mode=selection_mode,
        filters=stored_filters,
        message_template=message_template,
        recipient_count=len(rendered_messages),
    )
    SmsCampaignRecipient.objects.bulk_create([
        SmsCampaignRecipient(
            campaign=campaign,
            customer=customer,
            customer_name=customer.full_name,
            phone_number=customer.phone_number,
            message=message,
        )
        for customer, message in rendered_messages
    ])

    campaign_id = campaign.id

    def enqueue_campaign():
        from notifications.tasks import (
            dispatch_sms_campaign_recipients_task,
        )

        dispatch_sms_campaign_recipients_task.delay(campaign_id)

    transaction.on_commit(enqueue_campaign, robust=True)
    return campaign


def deliver_sms_campaign_recipient(*, recipient_id):
    delivery_error = None
    result = None

    with transaction.atomic():
        try:
            recipient = (
                SmsCampaignRecipient.objects
                .select_for_update(of=("self",))
                .select_related("campaign__store", "customer")
                .get(pk=recipient_id)
            )
        except SmsCampaignRecipient.DoesNotExist:
            return "missing"

        if recipient.status == SmsCampaignRecipient.Status.SENT:
            return "already_sent"
        if recipient.status == SmsCampaignRecipient.Status.CANCELLED:
            return "cancelled"

        customer = recipient.customer
        if (
            customer is None
            or customer.store_id != recipient.campaign.store_id
        ):
            recipient.status = SmsCampaignRecipient.Status.CANCELLED
            recipient.last_error = "Customer is no longer available."
            recipient.save(
                update_fields=["status", "last_error", "updated_at"]
            )
            return "cancelled"

        recipient.attempt_count += 1
        try:
            recipient.provider_message_id = send_customer_sms(
                phone_number=recipient.phone_number,
                message=recipient.message,
            )
        except Exception as error:
            recipient.status = SmsCampaignRecipient.Status.FAILED
            recipient.last_error = (
                f"{type(error).__name__}: {error}"
            )[:1000]
            recipient.sent_at = None
            delivery_error = error
            result = "failed"
        else:
            recipient.status = SmsCampaignRecipient.Status.SENT
            recipient.last_error = ""
            recipient.sent_at = timezone.now()
            result = "sent"

        recipient.save(
            update_fields=[
                "status",
                "attempt_count",
                "last_error",
                "provider_message_id",
                "sent_at",
                "updated_at",
            ]
        )

    if delivery_error is not None:
        raise delivery_error

    return result


def create_sale_completed_event(*, sale):
    if (
        sale.status != Sale.StatusChoices.COMPLETED
        or sale.completed_at is None
    ):
        raise ValueError(
            "A sale-completed notification requires a completed sale."
        )

    recipient_email = sale.store.notification_email.strip()

    if not recipient_email:
        return None

    event, _ = NotificationEvent.objects.get_or_create(
        sale=sale,
        event_type=NotificationEvent.EventType.SALE_COMPLETED,
        defaults={
            "payload": {
                "sale_id": sale.id,
                "sale_number": sale.sale_number,
                "store_id": sale.store_id,
                "store_name": sale.store.name,
                "seller_id": sale.seller_id,
                "customer_id": sale.customer_id,
                "recipient_email": recipient_email,
                "channel": sale.channel,
                "channel_label": sale.get_channel_display(),
                "total_amount": str(sale.total_amount),
                "completed_at": sale.completed_at.isoformat(),
            },
        },
    )

    return event


def create_sale_followup_sms_event(*, sale):
    if (
        sale.status != Sale.StatusChoices.COMPLETED
        or sale.completed_at is None
    ):
        raise ValueError(
            "A sale follow-up SMS requires a completed sale."
        )

    if sale.customer_id is None:
        return None

    customer = sale.customer

    try:
        sms_settings = StoreSmsSettings.objects.get(store_id=sale.store_id)
    except StoreSmsSettings.DoesNotExist:
        return None

    if not sms_settings.sale_followup_enabled:
        return None

    context = {
        "customer_name": customer.full_name,
        "store_name": sale.store.name,
        "sale_number": sale.sale_number,
        "total_amount": str(sale.total_amount),
        "purchase_date": sale.completed_at.date().isoformat(),
    }

    try:
        rendered_message = render_sms_template(
            message_template=(
                sms_settings.sale_followup_message_template
            ),
            context=context,
        )
    except ValueError:
        return None

    event, _ = NotificationEvent.objects.get_or_create(
        sale=sale,
        event_type=NotificationEvent.EventType.SALE_FOLLOWUP_SMS,
        defaults={
            "scheduled_for": sale.completed_at + timedelta(
                minutes=sms_settings.sale_followup_delay_minutes,
            ),
            "payload": {
                "sale_id": sale.id,
                "sale_number": sale.sale_number,
                "store_id": sale.store_id,
                "store_name": sale.store.name,
                "customer_id": customer.id,
                "customer_name": customer.full_name,
                "recipient_phone": customer.phone_number,
                "total_amount": str(sale.total_amount),
                "completed_at": sale.completed_at.isoformat(),
                "rendered_message": rendered_message,
            },
        },
    )

    return event


def cancel_sale_followup_sms_event(*, sale):
    return NotificationEvent.objects.filter(
        sale=sale,
        event_type=NotificationEvent.EventType.SALE_FOLLOWUP_SMS,
        status__in=[
            NotificationEvent.Status.PENDING,
            NotificationEvent.Status.FAILED,
        ],
    ).update(
        status=NotificationEvent.Status.CANCELLED,
        last_error="Sale was cancelled before SMS delivery.",
        updated_at=timezone.now(),
    )


def _sms_event_is_still_eligible(event):
    if event.sale.status != Sale.StatusChoices.COMPLETED:
        return False
    if event.sale.customer_id is None:
        return False
    try:
        sms_settings = StoreSmsSettings.objects.get(
            store_id=event.sale.store_id,
        )
    except StoreSmsSettings.DoesNotExist:
        return False

    return sms_settings.sale_followup_enabled


def deliver_notification_event(*, event_id):
    delivery_error = None
    result = None

    with transaction.atomic():
        try:
            event = (
                NotificationEvent.objects
                .select_for_update(of=("self",))
                .select_related(
                    "sale__store",
                    "sale__customer",
                )
                .get(pk=event_id)
            )
        except NotificationEvent.DoesNotExist:
            return "missing"

        if event.status == NotificationEvent.Status.SENT:
            return "already_sent"
        if event.status == NotificationEvent.Status.CANCELLED:
            return "cancelled"

        if (
            event.event_type == NotificationEvent.EventType.SALE_FOLLOWUP_SMS
            and event.scheduled_for is not None
            and event.scheduled_for > timezone.now()
        ):
            return "not_due"

        if (
            event.event_type == NotificationEvent.EventType.SALE_FOLLOWUP_SMS
            and not _sms_event_is_still_eligible(event)
        ):
            event.status = NotificationEvent.Status.CANCELLED
            event.last_error = "SMS is no longer eligible for delivery."
            event.save(
                update_fields=[
                    "status",
                    "last_error",
                    "updated_at",
                ]
            )
            return "cancelled"

        event.attempt_count += 1

        try:
            if event.event_type == NotificationEvent.EventType.SALE_COMPLETED:
                send_sale_completed_email(
                    recipient_email=event.payload["recipient_email"],
                    payload=event.payload,
                )
            elif (
                event.event_type
                == NotificationEvent.EventType.SALE_FOLLOWUP_SMS
            ):
                event.provider_message_id = send_customer_sms(
                    phone_number=event.payload["recipient_phone"],
                    message=event.payload["rendered_message"],
                )
            else:
                raise ValueError("Unsupported notification event type.")
        except Exception as error:
            event.status = NotificationEvent.Status.FAILED
            event.last_error = (
                f"{type(error).__name__}: {error}"
            )[:1000]
            event.sent_at = None
            delivery_error = error
            result = "failed"
        else:
            event.status = NotificationEvent.Status.SENT
            event.last_error = ""
            event.sent_at = timezone.now()
            result = "sent"

        event.save(
            update_fields=[
                "status",
                "provider_message_id",
                "attempt_count",
                "last_error",
                "sent_at",
                "updated_at",
            ]
        )

    if delivery_error is not None:
        raise delivery_error

    return result


def enqueue_notification_event_after_commit(*, event):
    event_id = event.id

    def enqueue():
        from notifications.tasks import (
            deliver_notification_event_task,
        )

        deliver_notification_event_task.delay(event_id)

    transaction.on_commit(
        enqueue,
        robust=True,
    )
