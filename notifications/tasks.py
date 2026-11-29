from celery import shared_task
from django.conf import settings
from django.utils import timezone

from notifications.email import EmailDeliveryError
from notifications.models import NotificationEvent, SmsCampaignRecipient
from notifications.services import (
    deliver_notification_event,
    deliver_sms_campaign_recipient,
)
from notifications.sms import SMSDeliveryError


@shared_task(
    bind=True,
    name="notifications.deliver_notification_event",
    max_retries=3,
)
def deliver_notification_event_task(self, event_id):
    try:
        return deliver_notification_event(
            event_id=event_id,
        )
    except (EmailDeliveryError, SMSDeliveryError) as error:
        countdown = min(
            10 * (2 ** self.request.retries),
            60,
        )

        raise self.retry(
            exc=error,
            countdown=countdown,
        ) from error


@shared_task(name="notifications.dispatch_due_sms_events")
def dispatch_due_sms_events_task():
    event_ids = list(
        NotificationEvent.objects.filter(
            event_type=NotificationEvent.EventType.SALE_FOLLOWUP_SMS,
            status=NotificationEvent.Status.PENDING,
            scheduled_for__lte=timezone.now(),
        )
        .order_by("scheduled_for", "id")
        .values_list("id", flat=True)[:settings.SMS_DISPATCH_BATCH_SIZE]
    )

    for event_id in event_ids:
        deliver_notification_event_task.delay(event_id)

    return len(event_ids)


@shared_task(
    bind=True,
    name="notifications.deliver_sms_campaign_recipient",
    max_retries=3,
)
def deliver_sms_campaign_recipient_task(self, recipient_id):
    try:
        return deliver_sms_campaign_recipient(
            recipient_id=recipient_id,
        )
    except SMSDeliveryError as error:
        countdown = min(
            10 * (2 ** self.request.retries),
            60,
        )
        raise self.retry(
            exc=error,
            countdown=countdown,
        ) from error


@shared_task(name="notifications.dispatch_sms_campaign_recipients")
def dispatch_sms_campaign_recipients_task(campaign_id=None):
    recipients = SmsCampaignRecipient.objects.filter(
        status=SmsCampaignRecipient.Status.PENDING,
    )
    if campaign_id is not None:
        recipients = recipients.filter(campaign_id=campaign_id)

    recipient_ids = list(
        recipients
        .order_by("created_at", "id")
        .values_list("id", flat=True)[:settings.SMS_DISPATCH_BATCH_SIZE]
    )

    for recipient_id in recipient_ids:
        deliver_sms_campaign_recipient_task.delay(recipient_id)

    return len(recipient_ids)
