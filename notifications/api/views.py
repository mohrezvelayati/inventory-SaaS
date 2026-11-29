from django.http import Http404
from django.db.models import Count, Q
from rest_framework import generics
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status
from drf_spectacular.utils import extend_schema

from notifications.api.serializers import (
    SmsAudienceCustomerSerializer,
    SmsAudienceFilterSerializer,
    SmsCampaignCreateSerializer,
    SmsCampaignRecipientSerializer,
    SmsCampaignSerializer,
    SmsEventSerializer,
    StoreSmsSettingsSerializer,
)
from notifications.models import (
    NotificationEvent,
    SmsCampaign,
    SmsCampaignRecipient,
    StoreSmsSettings,
)
from notifications.services import create_sms_campaign, get_sms_audience_queryset
from stores.permissions import CanManageMembers
from stores.services import MembershipResolutionError, get_current_membership


def campaign_queryset_with_counts():
    return SmsCampaign.objects.select_related("created_by").annotate(
        pending_count=Count(
            "recipients",
            filter=Q(
                recipients__status=SmsCampaignRecipient.Status.PENDING
            ),
        ),
        sent_count=Count(
            "recipients",
            filter=Q(recipients__status=SmsCampaignRecipient.Status.SENT),
        ),
        failed_count=Count(
            "recipients",
            filter=Q(recipients__status=SmsCampaignRecipient.Status.FAILED),
        ),
        cancelled_count=Count(
            "recipients",
            filter=Q(
                recipients__status=SmsCampaignRecipient.Status.CANCELLED
            ),
        ),
    )


class StoreSmsSettingsView(generics.RetrieveUpdateAPIView):
    serializer_class = StoreSmsSettingsSerializer
    permission_classes = [IsAuthenticated, CanManageMembers]
    http_method_names = ["get", "patch", "head", "options"]

    def get_object(self):
        try:
            membership = get_current_membership(self.request.user)
        except MembershipResolutionError as error:
            raise Http404("Store not found.") from error

        try:
            return StoreSmsSettings.objects.get(
                store_id=membership.store_id,
            )
        except StoreSmsSettings.DoesNotExist:
            return StoreSmsSettings(store=membership.store)


class SmsEventListView(generics.ListAPIView):
    serializer_class = SmsEventSerializer
    permission_classes = [IsAuthenticated, CanManageMembers]

    def get_queryset(self):
        try:
            membership = get_current_membership(self.request.user)
        except MembershipResolutionError as error:
            raise Http404("Store not found.") from error

        return (
            NotificationEvent.objects
            .filter(
                sale__store_id=membership.store_id,
                event_type=NotificationEvent.EventType.SALE_FOLLOWUP_SMS,
            )
            .select_related("sale")
            .order_by("-created_at", "-id")
        )


class SmsAudienceListView(generics.ListAPIView):
    serializer_class = SmsAudienceCustomerSerializer
    permission_classes = [IsAuthenticated, CanManageMembers]

    @extend_schema(parameters=[SmsAudienceFilterSerializer])
    def get(self, request, *args, **kwargs):
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        try:
            membership = get_current_membership(self.request.user)
        except MembershipResolutionError as error:
            raise Http404("Store not found.") from error

        filter_serializer = SmsAudienceFilterSerializer(
            data=self.request.query_params,
        )
        filter_serializer.is_valid(raise_exception=True)
        return get_sms_audience_queryset(
            store=membership.store,
            filters=filter_serializer.validated_data,
        )


class SmsCampaignListCreateView(generics.ListCreateAPIView):
    permission_classes = [IsAuthenticated, CanManageMembers]

    def get_serializer_class(self):
        if self.request.method == "POST":
            return SmsCampaignCreateSerializer
        return SmsCampaignSerializer

    def get_queryset(self):
        try:
            membership = get_current_membership(self.request.user)
        except MembershipResolutionError as error:
            raise Http404("Store not found.") from error

        return (
            campaign_queryset_with_counts()
            .filter(store_id=membership.store_id)
            .order_by("-created_at", "-id")
        )

    @extend_schema(
        request=SmsCampaignCreateSerializer,
        responses={201: SmsCampaignSerializer},
    )
    def create(self, request, *args, **kwargs):
        try:
            membership = get_current_membership(request.user)
        except MembershipResolutionError as error:
            raise Http404("Store not found.") from error

        input_serializer = SmsCampaignCreateSerializer(data=request.data)
        input_serializer.is_valid(raise_exception=True)
        data = input_serializer.validated_data
        campaign = create_sms_campaign(
            store=membership.store,
            user=request.user,
            selection_mode=data["selection_mode"],
            message_template=data["message_template"],
            filters=data.get("filters", {}),
            customer_ids=data.get("customer_ids", []),
        )
        campaign = campaign_queryset_with_counts().get(pk=campaign.pk)
        return Response(
            SmsCampaignSerializer(campaign).data,
            status=status.HTTP_201_CREATED,
        )


class SmsCampaignRecipientListView(generics.ListAPIView):
    serializer_class = SmsCampaignRecipientSerializer
    permission_classes = [IsAuthenticated, CanManageMembers]

    def get_queryset(self):
        try:
            membership = get_current_membership(self.request.user)
        except MembershipResolutionError as error:
            raise Http404("Campaign not found.") from error

        campaign_id = self.kwargs["campaign_id"]
        if not SmsCampaign.objects.filter(
            id=campaign_id,
            store_id=membership.store_id,
        ).exists():
            raise Http404("Campaign not found.")

        return (
            SmsCampaignRecipient.objects
            .filter(campaign_id=campaign_id)
            .order_by("created_at", "id")
        )
