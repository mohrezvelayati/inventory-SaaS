import json
from datetime import timedelta
from decimal import Decimal
from unittest.mock import MagicMock, patch

from celery.exceptions import Retry
from django.db import transaction
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework import status

from notifications.models import (
    NotificationEvent,
    SmsCampaign,
    SmsCampaignRecipient,
    StoreSmsSettings,
)
from notifications.services import (
    deliver_notification_event,
    deliver_sms_campaign_recipient,
)
from notifications.sms import SMSDeliveryError, fake_outbox, send_customer_sms
from notifications.tasks import (
    deliver_notification_event_task,
    deliver_sms_campaign_recipient_task,
    dispatch_sms_campaign_recipients_task,
    dispatch_due_sms_events_task,
)
from sales.services import cancel_sale, complete_sale
from stores.models import Permission, StoreMembership
from tests.factories import (
    authenticated_client,
    create_customer,
    create_product,
    create_sale,
    create_sale_item,
    create_store,
    create_user,
    create_variant,
    grant_permission,
)


class SmsSettingsApiTests(TestCase):
    def setUp(self):
        self.manager = create_user()
        self.store, _ = create_store(self.manager)
        self.client = authenticated_client(self.manager)

    def test_manager_can_read_and_update_own_sms_settings(self):
        get_response = self.client.get(
            "/api/v1/notifications/sms-settings/"
        )
        patch_response = self.client.patch(
            "/api/v1/notifications/sms-settings/",
            {
                "sale_followup_enabled": True,
                "sale_followup_delay_minutes": 120,
                "sale_followup_message_template": (
                    "{customer_name} عزیز، از {store_name} متشکریم."
                ),
            },
            format="json",
        )

        self.assertEqual(get_response.status_code, status.HTTP_200_OK)
        self.assertFalse(get_response.data["sale_followup_enabled"])
        self.assertEqual(patch_response.status_code, status.HTTP_200_OK)
        self.assertTrue(patch_response.data["sale_followup_enabled"])
        self.assertEqual(
            patch_response.data["sale_followup_delay_minutes"],
            120,
        )
        self.assertIn("مشتری نمونه", patch_response.data["preview"])
        self.assertIn(
            "customer_name",
            patch_response.data["available_variables"],
        )

        sms_settings = StoreSmsSettings.objects.get(store=self.store)
        self.assertEqual(sms_settings.sale_followup_delay_minutes, 120)

    def test_sms_settings_reject_unknown_template_variable(self):
        response = self.client.patch(
            "/api/v1/notifications/sms-settings/",
            {
                "sale_followup_message_template": (
                    "Your code is {unsafe_value}"
                ),
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("sale_followup_message_template", response.data)

    def test_sms_settings_reject_delay_outside_allowed_range(self):
        response = self.client.patch(
            "/api/v1/notifications/sms-settings/",
            {"sale_followup_delay_minutes": 1},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("sale_followup_delay_minutes", response.data)

    def test_non_manager_cannot_access_sms_settings(self):
        seller = create_user()
        StoreMembership.objects.create(
            store=self.store,
            user=seller,
            role=StoreMembership.RoleChoices.SELLER,
        )

        response = authenticated_client(seller).get(
            "/api/v1/notifications/sms-settings/"
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_manager_can_enable_and_revoke_sms_access_for_seller(self):
        seller = create_user()
        membership = StoreMembership.objects.create(
            store=self.store,
            user=seller,
            role=StoreMembership.RoleChoices.SELLER,
        )
        permission = Permission.objects.get(code="manage_sms")

        assignment_response = self.client.post(
            f"/api/v1/stores/members/{membership.id}/permissions/",
            {"permission": permission.id},
            format="json",
        )

        self.assertEqual(
            assignment_response.status_code,
            status.HTTP_201_CREATED,
        )

        seller_client = authenticated_client(seller)
        settings_response = seller_client.patch(
            "/api/v1/notifications/sms-settings/",
            {"sale_followup_enabled": True},
            format="json",
        )
        history_response = seller_client.get(
            "/api/v1/notifications/sms-events/"
        )

        self.assertEqual(settings_response.status_code, status.HTTP_200_OK)
        self.assertEqual(history_response.status_code, status.HTTP_200_OK)

        revoke_response = self.client.delete(
            (
                f"/api/v1/stores/members/{membership.id}/permissions/"
                f"{assignment_response.data['id']}/"
            )
        )
        denied_response = seller_client.get(
            "/api/v1/notifications/sms-settings/"
        )

        self.assertEqual(revoke_response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertEqual(denied_response.status_code, status.HTTP_403_FORBIDDEN)

    def test_settings_are_isolated_per_store(self):
        self.client.patch(
            "/api/v1/notifications/sms-settings/",
            {"sale_followup_enabled": True},
            format="json",
        )
        other_manager = create_user()
        create_store(other_manager)

        response = authenticated_client(other_manager).get(
            "/api/v1/notifications/sms-settings/"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data["sale_followup_enabled"])


class SaleFollowupSmsTests(TestCase):
    def setUp(self):
        fake_outbox.clear()
        self.addCleanup(fake_outbox.clear)
        self.user = create_user()
        self.store, self.membership = create_store(self.user)
        self.customer = create_customer(
            self.store,
            full_name="Ali Ahmadi",
            phone_number="09121234567",
        )
        StoreSmsSettings.objects.create(
            store=self.store,
            sale_followup_enabled=True,
            sale_followup_delay_minutes=60,
            sale_followup_message_template=(
                "{customer_name} عزیز، خرید {sale_number} از "
                "{store_name} ثبت شد."
            ),
        )
        product = create_product(self.store)
        self.variant = create_variant(
            product,
            current_stock=3,
            sale_price=Decimal("1000"),
        )
        self.sale = create_sale(
            self.store,
            self.membership,
            customer=self.customer,
            total_amount=Decimal("1000"),
        )
        create_sale_item(
            self.sale,
            self.variant,
            quantity=1,
            final_price=Decimal("1000"),
        )

    def complete(self):
        complete_sale(sale=self.sale, user=self.user)
        self.sale.refresh_from_db()
        return NotificationEvent.objects.get(
            sale=self.sale,
            event_type=NotificationEvent.EventType.SALE_FOLLOWUP_SMS,
        )

    def test_checkout_creates_scheduled_sms_snapshot(self):
        event = self.complete()

        self.assertEqual(event.status, NotificationEvent.Status.PENDING)
        self.assertEqual(
            event.scheduled_for,
            self.sale.completed_at + timedelta(minutes=60),
        )
        self.assertEqual(
            event.payload["recipient_phone"],
            self.customer.phone_number,
        )
        self.assertIn("Ali Ahmadi", event.payload["rendered_message"])
        self.assertIn(str(self.sale.sale_number), event.payload["rendered_message"])
        self.assertEqual(fake_outbox, [])

    def test_sale_and_scheduled_sms_roll_back_together(self):
        with self.assertRaises(RuntimeError):
            with transaction.atomic():
                complete_sale(sale=self.sale, user=self.user)
                raise RuntimeError("Force outer rollback.")

        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, "draft")
        self.assertFalse(
            NotificationEvent.objects.filter(
                sale=self.sale,
                event_type=NotificationEvent.EventType.SALE_FOLLOWUP_SMS,
            ).exists()
        )

    def test_due_event_is_sent_once_and_records_provider_id(self):
        event = self.complete()
        event.scheduled_for = timezone.now() - timedelta(minutes=1)
        event.save(update_fields=["scheduled_for"])

        first_result = deliver_notification_event(event_id=event.id)
        second_result = deliver_notification_event(event_id=event.id)
        event.refresh_from_db()

        self.assertEqual(first_result, "sent")
        self.assertEqual(second_result, "already_sent")
        self.assertEqual(event.status, NotificationEvent.Status.SENT)
        self.assertEqual(event.provider_message_id, "fake-1")
        self.assertEqual(event.attempt_count, 1)
        self.assertEqual(len(fake_outbox), 1)

    def test_deleted_customer_cancels_due_event(self):
        event = self.complete()
        event.scheduled_for = timezone.now() - timedelta(minutes=1)
        event.save(update_fields=["scheduled_for"])
        self.customer.delete()

        result = deliver_notification_event(event_id=event.id)
        event.refresh_from_db()

        self.assertEqual(result, "cancelled")
        self.assertEqual(event.status, NotificationEvent.Status.CANCELLED)
        self.assertEqual(fake_outbox, [])

    @patch(
        "notifications.tasks.deliver_notification_event",
        side_effect=SMSDeliveryError("SMS.ir is temporarily unavailable."),
    )
    def test_task_retries_temporary_sms_failure(self, deliver_mock):
        event = self.complete()

        with patch.object(
            deliver_notification_event_task,
            "retry",
            side_effect=Retry(),
        ) as retry_mock:
            with self.assertRaises(Retry):
                deliver_notification_event_task.run(event.id)

        deliver_mock.assert_called_once_with(event_id=event.id)
        retry_mock.assert_called_once()
        self.assertEqual(retry_mock.call_args.kwargs["countdown"], 10)

    def test_cancelling_sale_cancels_pending_sms(self):
        event = self.complete()

        cancel_sale(sale=self.sale, user=self.user)
        event.refresh_from_db()

        self.assertEqual(event.status, NotificationEvent.Status.CANCELLED)

    @patch("notifications.tasks.deliver_notification_event_task.delay")
    def test_dispatcher_queues_only_due_sms_events(self, delay_mock):
        due_event = self.complete()
        due_event.scheduled_for = timezone.now() - timedelta(minutes=1)
        due_event.save(update_fields=["scheduled_for"])

        other_sale = create_sale(
            self.store,
            self.membership,
            customer=self.customer,
            status="completed",
        )
        future_event = NotificationEvent.objects.create(
            sale=other_sale,
            event_type=NotificationEvent.EventType.SALE_FOLLOWUP_SMS,
            scheduled_for=timezone.now() + timedelta(hours=1),
            payload={},
        )

        queued_count = dispatch_due_sms_events_task()

        self.assertEqual(queued_count, 1)
        delay_mock.assert_called_once_with(due_event.id)
        self.assertNotEqual(due_event.id, future_event.id)

    def test_sms_history_is_tenant_scoped(self):
        event = self.complete()
        other_user = create_user()
        create_store(other_user)

        own_response = authenticated_client(self.user).get(
            "/api/v1/notifications/sms-events/"
        )
        other_response = authenticated_client(other_user).get(
            "/api/v1/notifications/sms-events/"
        )

        self.assertEqual(own_response.status_code, status.HTTP_200_OK)
        self.assertEqual(own_response.data["count"], 1)
        self.assertEqual(own_response.data["results"][0]["id"], event.id)
        self.assertEqual(other_response.status_code, status.HTTP_200_OK)
        self.assertEqual(other_response.data["count"], 0)


class SmsCampaignApiTests(TestCase):
    def setUp(self):
        fake_outbox.clear()
        self.addCleanup(fake_outbox.clear)
        self.manager = create_user()
        self.store, self.membership = create_store(
            self.manager,
            name="Dastaket Store",
        )
        self.client = authenticated_client(self.manager)
        self.ali = create_customer(
            self.store,
            full_name="Ali Ahmadi",
            phone_number="09121234567",
            gender="male",
            age=30,
        )
        self.sara = create_customer(
            self.store,
            full_name="Sara Karimi",
            phone_number="09121111111",
            gender="female",
            age=24,
        )

    def test_audience_filters_gender_age_and_purchase_date(self):
        purchased_at = timezone.now() - timedelta(days=2)
        create_sale(
            self.store,
            self.membership,
            customer=self.sara,
            status="completed",
            completed_at=purchased_at,
        )
        create_sale(
            self.store,
            self.membership,
            customer=self.ali,
            status="completed",
            completed_at=timezone.now() - timedelta(days=30),
        )
        other_manager = create_user()
        other_store, _ = create_store(other_manager)
        create_customer(
            other_store,
            gender="female",
            age=24,
        )

        response = self.client.get(
            "/api/v1/notifications/sms-audience/",
            {
                "gender": "female",
                "age_min": 20,
                "age_max": 25,
                "purchased_from": (
                    timezone.localdate() - timedelta(days=7)
                ).isoformat(),
                "purchased_to": timezone.localdate().isoformat(),
            },
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(response.data["results"][0]["id"], self.sara.id)
        self.assertIsNotNone(
            response.data["results"][0]["last_purchase_at"]
        )

    def test_audience_rejects_inverted_ranges(self):
        response = self.client.get(
            "/api/v1/notifications/sms-audience/",
            {
                "age_min": 40,
                "age_max": 20,
                "purchased_from": "2026-11-20",
                "purchased_to": "2026-11-01",
            },
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("age_max", response.data)
        self.assertIn("purchased_to", response.data)

    @patch(
        "notifications.tasks.dispatch_sms_campaign_recipients_task.delay"
    )
    def test_selected_campaign_personalizes_and_queues_after_commit(
        self,
        delay_mock,
    ):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(
                "/api/v1/notifications/sms-campaigns/",
                {
                    "selection_mode": "selected",
                    "customer_ids": [self.ali.id, self.sara.id],
                    "message_template": (
                        "{customer_name} عزیز، از {store_name} دیدن کنید."
                    ),
                },
                format="json",
            )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        campaign = SmsCampaign.objects.get(pk=response.data["id"])
        self.assertEqual(campaign.recipient_count, 2)
        recipients = {
            recipient.customer_name: recipient
            for recipient in campaign.recipients.all()
        }
        self.assertIn("Ali Ahmadi", recipients["Ali Ahmadi"].message)
        self.assertIn("Dastaket Store", recipients["Ali Ahmadi"].message)
        self.assertIn("Sara Karimi", recipients["Sara Karimi"].message)
        delay_mock.assert_called_once_with(campaign.id)

    def test_selected_campaign_rejects_cross_store_customer(self):
        other_manager = create_user()
        other_store, _ = create_store(other_manager)
        other_customer = create_customer(
            other_store,
        )

        response = self.client.post(
            "/api/v1/notifications/sms-campaigns/",
            {
                "selection_mode": "selected",
                "customer_ids": [other_customer.id],
                "message_template": "سلام {customer_name}",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("customer_ids", response.data)
        self.assertFalse(SmsCampaign.objects.exists())

    def test_all_matching_campaign_uses_validated_filters(self):
        response = self.client.post(
            "/api/v1/notifications/sms-campaigns/",
            {
                "selection_mode": "all_matching",
                "filters": {"gender": "female", "age_max": 25},
                "message_template": "سلام {customer_name}",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        campaign = SmsCampaign.objects.get(pk=response.data["id"])
        recipient = campaign.recipients.get()
        self.assertEqual(campaign.recipient_count, 1)
        self.assertEqual(recipient.customer_id, self.sara.id)
        self.assertEqual(
            campaign.filters,
            {"gender": "female", "age_max": 25},
        )

    @override_settings(SMS_CAMPAIGN_MAX_RECIPIENTS=1)
    def test_campaign_recipient_limit_is_enforced(self):
        response = self.client.post(
            "/api/v1/notifications/sms-campaigns/",
            {
                "selection_mode": "all_matching",
                "message_template": "سلام {customer_name}",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("recipients", response.data)

    def test_campaign_history_and_recipients_are_tenant_scoped(self):
        response = self.client.post(
            "/api/v1/notifications/sms-campaigns/",
            {
                "selection_mode": "selected",
                "customer_ids": [self.ali.id],
                "message_template": "سلام {customer_name}",
            },
            format="json",
        )
        campaign_id = response.data["id"]
        other_manager = create_user()
        create_store(other_manager)
        other_client = authenticated_client(other_manager)

        own_list = self.client.get(
            "/api/v1/notifications/sms-campaigns/"
        )
        other_list = other_client.get(
            "/api/v1/notifications/sms-campaigns/"
        )
        hidden_recipients = other_client.get(
            f"/api/v1/notifications/sms-campaigns/{campaign_id}/recipients/"
        )

        self.assertEqual(own_list.data["count"], 1)
        self.assertEqual(
            own_list.data["results"][0]["status"],
            "processing",
        )
        self.assertEqual(other_list.data["count"], 0)
        self.assertEqual(
            hidden_recipients.status_code,
            status.HTTP_404_NOT_FOUND,
        )

    def test_non_manager_cannot_access_campaign_endpoints(self):
        seller = create_user()
        StoreMembership.objects.create(
            store=self.store,
            user=seller,
            role=StoreMembership.RoleChoices.SELLER,
        )

        response = authenticated_client(seller).get(
            "/api/v1/notifications/sms-audience/"
        )

        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_seller_with_manage_sms_can_manage_campaigns(self):
        seller = create_user()
        membership = StoreMembership.objects.create(
            store=self.store,
            user=seller,
            role=StoreMembership.RoleChoices.SELLER,
        )
        grant_permission(membership, "manage_sms")
        seller_client = authenticated_client(seller)

        audience_response = seller_client.get(
            "/api/v1/notifications/sms-audience/"
        )
        campaign_response = seller_client.post(
            "/api/v1/notifications/sms-campaigns/",
            {
                "selection_mode": "selected",
                "customer_ids": [self.ali.id],
                "message_template": "سلام {customer_name}",
            },
            format="json",
        )
        list_response = seller_client.get(
            "/api/v1/notifications/sms-campaigns/"
        )
        recipients_response = seller_client.get(
            (
                "/api/v1/notifications/sms-campaigns/"
                f"{campaign_response.data['id']}/recipients/"
            )
        )

        self.assertEqual(audience_response.status_code, status.HTTP_200_OK)
        self.assertEqual(campaign_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(recipients_response.status_code, status.HTTP_200_OK)


class SmsCampaignDeliveryTests(TestCase):
    def setUp(self):
        fake_outbox.clear()
        self.addCleanup(fake_outbox.clear)
        self.manager = create_user()
        self.store, _ = create_store(self.manager)
        self.customer = create_customer(
            self.store,
            full_name="Ali Ahmadi",
            phone_number="09121234567",
        )
        self.campaign = SmsCampaign.objects.create(
            store=self.store,
            created_by=self.manager,
            selection_mode=SmsCampaign.SelectionMode.SELECTED,
            message_template="سلام {customer_name}",
            recipient_count=1,
        )
        self.recipient = SmsCampaignRecipient.objects.create(
            campaign=self.campaign,
            customer=self.customer,
            customer_name=self.customer.full_name,
            phone_number=self.customer.phone_number,
            message="سلام Ali Ahmadi",
        )

    def test_recipient_is_sent_once_and_provider_id_is_recorded(self):
        first_result = deliver_sms_campaign_recipient(
            recipient_id=self.recipient.id
        )
        second_result = deliver_sms_campaign_recipient(
            recipient_id=self.recipient.id
        )
        self.recipient.refresh_from_db()

        self.assertEqual(first_result, "sent")
        self.assertEqual(second_result, "already_sent")
        self.assertEqual(
            self.recipient.status,
            SmsCampaignRecipient.Status.SENT,
        )
        self.assertEqual(self.recipient.provider_message_id, "fake-1")
        self.assertEqual(self.recipient.attempt_count, 1)
        self.assertEqual(len(fake_outbox), 1)

    def test_deleted_customer_cancels_pending_recipient(self):
        self.customer.delete()

        result = deliver_sms_campaign_recipient(
            recipient_id=self.recipient.id
        )
        self.recipient.refresh_from_db()

        self.assertEqual(result, "cancelled")
        self.assertEqual(
            self.recipient.status,
            SmsCampaignRecipient.Status.CANCELLED,
        )
        self.assertEqual(fake_outbox, [])

    @patch(
        "notifications.tasks.deliver_sms_campaign_recipient",
        side_effect=SMSDeliveryError("SMS.ir is temporarily unavailable."),
    )
    def test_delivery_task_retries_temporary_sms_failure(self, deliver_mock):
        with patch.object(
            deliver_sms_campaign_recipient_task,
            "retry",
            side_effect=Retry(),
        ) as retry_mock:
            with self.assertRaises(Retry):
                deliver_sms_campaign_recipient_task.run(self.recipient.id)

        deliver_mock.assert_called_once_with(recipient_id=self.recipient.id)
        retry_mock.assert_called_once()
        self.assertEqual(retry_mock.call_args.kwargs["countdown"], 10)

    @patch("notifications.tasks.deliver_sms_campaign_recipient_task.delay")
    def test_dispatcher_queues_only_pending_recipients(self, delay_mock):
        sent_recipient = SmsCampaignRecipient.objects.create(
            campaign=self.campaign,
            customer=create_customer(
                self.store,
                phone_number="09120000000",
            ),
            customer_name="Already Sent",
            phone_number="09120000000",
            message="sent",
            status=SmsCampaignRecipient.Status.SENT,
        )

        queued_count = dispatch_sms_campaign_recipients_task(
            self.campaign.id
        )

        self.assertEqual(queued_count, 1)
        delay_mock.assert_called_once_with(self.recipient.id)
        self.assertNotEqual(sent_recipient.id, self.recipient.id)


class SmsIrAdapterTests(TestCase):
    @override_settings(
        CUSTOMER_SMS_BACKEND="sms_ir",
        SMS_IR_API_KEY="test-api-key",
        SMS_IR_LINE_NUMBER="30001234567890",
        SMS_REQUEST_TIMEOUT=5,
    )
    @patch("notifications.sms.request.urlopen")
    def test_sms_ir_request_and_response_mapping(self, urlopen_mock):
        response = MagicMock()
        response.read.return_value = json.dumps(
            {
                "status": 1,
                "data": {
                    "packId": 99,
                    "messageIds": [12345],
                },
            }
        ).encode("utf-8")
        urlopen_mock.return_value.__enter__.return_value = response

        provider_message_id = send_customer_sms(
            phone_number="09121234567",
            message="پیام آزمایشی",
        )

        self.assertEqual(provider_message_id, "12345")
        http_request = urlopen_mock.call_args.args[0]
        request_body = json.loads(http_request.data.decode("utf-8"))
        self.assertEqual(
            http_request.full_url,
            "https://api.sms.ir/v1/send/bulk",
        )
        self.assertEqual(request_body["mobiles"], ["09121234567"])
        self.assertEqual(request_body["messageText"], "پیام آزمایشی")
        self.assertEqual(request_body["lineNumber"], 30001234567890)
