from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field

from customers.models import Customer
from notifications.models import (
    NotificationEvent,
    SmsCampaign,
    SmsCampaignRecipient,
    StoreSmsSettings,
)
from notifications.services import (
    CAMPAIGN_SMS_TEMPLATE_VARIABLES,
    SMS_TEMPLATE_VARIABLES,
    render_sms_template,
    validate_sms_template,
)


class SmsAudienceFilterSerializer(serializers.Serializer):
    search = serializers.CharField(required=False, allow_blank=True)
    gender = serializers.ChoiceField(
        choices=Customer.GenderChoices.choices,
        required=False,
    )
    age_min = serializers.IntegerField(min_value=0, required=False)
    age_max = serializers.IntegerField(min_value=0, required=False)
    purchased_from = serializers.DateField(required=False)
    purchased_to = serializers.DateField(required=False)

    def validate(self, attrs):
        errors = {}
        age_min = attrs.get("age_min")
        age_max = attrs.get("age_max")
        if age_min is not None and age_max is not None and age_min > age_max:
            errors["age_max"] = (
                "age_max must be greater than or equal to age_min."
            )

        purchased_from = attrs.get("purchased_from")
        purchased_to = attrs.get("purchased_to")
        if (
            purchased_from is not None
            and purchased_to is not None
            and purchased_from > purchased_to
        ):
            errors["purchased_to"] = (
                "purchased_to must be on or after purchased_from."
            )

        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class SmsAudienceCustomerSerializer(serializers.ModelSerializer):
    last_purchase_at = serializers.DateTimeField(
        read_only=True,
        allow_null=True,
    )

    class Meta:
        model = Customer
        fields = [
            "id",
            "full_name",
            "phone_number",
            "gender",
            "age",
            "last_purchase_at",
        ]
        read_only_fields = fields


class SmsCampaignCreateSerializer(serializers.Serializer):
    selection_mode = serializers.ChoiceField(
        choices=SmsCampaign.SelectionMode.choices,
    )
    message_template = serializers.CharField(
        max_length=500,
        trim_whitespace=True,
    )
    customer_ids = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        required=False,
        default=list,
    )
    filters = SmsAudienceFilterSerializer(
        required=False,
        default=dict,
    )

    def validate_message_template(self, value):
        try:
            return validate_sms_template(
                value,
                allowed_variables=CAMPAIGN_SMS_TEMPLATE_VARIABLES,
            )
        except ValueError as error:
            raise serializers.ValidationError(
                "Invalid message template."
            ) from error

    def validate(self, attrs):
        selection_mode = attrs["selection_mode"]
        customer_ids = attrs.get("customer_ids", [])
        if (
            selection_mode == SmsCampaign.SelectionMode.SELECTED
            and not customer_ids
        ):
            raise serializers.ValidationError({
                "customer_ids": "Select at least one customer."
            })
        return attrs


class SmsCampaignSerializer(serializers.ModelSerializer):
    created_by_name = serializers.CharField(
        source="created_by.full_name",
        read_only=True,
    )
    pending_count = serializers.IntegerField(read_only=True, default=0)
    sent_count = serializers.IntegerField(read_only=True, default=0)
    failed_count = serializers.IntegerField(read_only=True, default=0)
    cancelled_count = serializers.IntegerField(read_only=True, default=0)
    status = serializers.SerializerMethodField()

    class Meta:
        model = SmsCampaign
        fields = [
            "id",
            "selection_mode",
            "filters",
            "message_template",
            "recipient_count",
            "pending_count",
            "sent_count",
            "failed_count",
            "cancelled_count",
            "status",
            "created_by_name",
            "created_at",
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.CharField())
    def get_status(self, obj):
        if obj.pending_count:
            return "processing"
        if obj.failed_count and obj.sent_count:
            return "partially_failed"
        if obj.failed_count:
            return "failed"
        if obj.sent_count:
            return "completed"
        return "cancelled"


class SmsCampaignRecipientSerializer(serializers.ModelSerializer):
    class Meta:
        model = SmsCampaignRecipient
        fields = [
            "id",
            "customer",
            "customer_name",
            "phone_number",
            "message",
            "status",
            "attempt_count",
            "last_error",
            "provider_message_id",
            "sent_at",
            "created_at",
        ]
        read_only_fields = fields


class StoreSmsSettingsSerializer(serializers.ModelSerializer):
    available_variables = serializers.SerializerMethodField()
    preview = serializers.SerializerMethodField()

    class Meta:
        model = StoreSmsSettings
        fields = [
            "sale_followup_enabled",
            "sale_followup_delay_minutes",
            "sale_followup_message_template",
            "available_variables",
            "preview",
            "updated_at",
        ]
        read_only_fields = [
            "available_variables",
            "preview",
            "updated_at",
        ]

    def validate_sale_followup_message_template(self, value):
        try:
            return validate_sms_template(value)
        except ValueError:
            raise serializers.ValidationError("Invalid SMS template.")

    @extend_schema_field(
        serializers.ListField(child=serializers.CharField())
    )
    def get_available_variables(self, obj):
        return sorted(SMS_TEMPLATE_VARIABLES)

    @extend_schema_field(serializers.CharField())
    def get_preview(self, obj):
        return render_sms_template(
            message_template=obj.sale_followup_message_template,
            context={
                "customer_name": "مشتری نمونه",
                "store_name": obj.store.name,
                "sale_number": 123,
                "total_amount": "2500000",
                "purchase_date": "2026-11-28",
            },
        )


class SmsEventSerializer(serializers.ModelSerializer):
    sale_number = serializers.IntegerField(
        source="sale.sale_number",
        read_only=True,
    )
    customer_id = serializers.SerializerMethodField()
    customer_name = serializers.SerializerMethodField()
    recipient_phone = serializers.SerializerMethodField()
    message = serializers.SerializerMethodField()

    class Meta:
        model = NotificationEvent
        fields = [
            "id",
            "sale",
            "sale_number",
            "customer_id",
            "customer_name",
            "recipient_phone",
            "message",
            "status",
            "scheduled_for",
            "sent_at",
            "attempt_count",
            "last_error",
            "provider_message_id",
            "created_at",
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_customer_id(self, obj):
        return obj.payload.get("customer_id")

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_customer_name(self, obj):
        return obj.payload.get("customer_name")

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_recipient_phone(self, obj):
        return obj.payload.get("recipient_phone")

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_message(self, obj):
        return obj.payload.get("rendered_message")
