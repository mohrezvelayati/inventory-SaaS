import json
from urllib import error, request

from django.conf import settings


class SMSDeliveryError(RuntimeError):
    pass


fake_outbox = []


def send_customer_sms(*, phone_number, message):
    backend = settings.CUSTOMER_SMS_BACKEND

    if backend == "fake":
        provider_message_id = f"fake-{len(fake_outbox) + 1}"
        fake_outbox.append(
            {
                "phone_number": phone_number,
                "message": message,
                "provider_message_id": provider_message_id,
            }
        )
        return provider_message_id

    if backend == "disabled":
        raise SMSDeliveryError("Customer SMS delivery is disabled.")

    if backend != "sms_ir":
        raise SMSDeliveryError("Unknown customer SMS backend.")

    if not settings.SMS_IR_API_KEY or not settings.SMS_IR_LINE_NUMBER:
        raise SMSDeliveryError("SMS.ir is not configured.")

    try:
        line_number = int(settings.SMS_IR_LINE_NUMBER)
    except (TypeError, ValueError) as exc:
        raise SMSDeliveryError("SMS.ir line number is invalid.") from exc

    body = json.dumps(
        {
            "lineNumber": line_number,
            "messageText": message,
            "mobiles": [phone_number],
            "sendDateTime": None,
        }
    ).encode("utf-8")
    http_request = request.Request(
        "https://api.sms.ir/v1/send/bulk",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-API-KEY": settings.SMS_IR_API_KEY,
        },
        method="POST",
    )

    try:
        with request.urlopen(
            http_request,
            timeout=settings.SMS_REQUEST_TIMEOUT,
        ) as response:
            response_data = json.loads(response.read().decode("utf-8"))
    except (error.URLError, TimeoutError, ValueError) as exc:
        raise SMSDeliveryError("SMS.ir request failed.") from exc

    if response_data.get("status") not in (1, 200):
        raise SMSDeliveryError("SMS.ir rejected the message.")

    data = response_data.get("data") or {}
    message_ids = data.get("messageIds") or []
    provider_message_id = (
        message_ids[0]
        if message_ids
        else data.get("packId")
    )

    if provider_message_id is None:
        raise SMSDeliveryError("SMS.ir returned no message identifier.")

    return str(provider_message_id)
