from django.urls import path

from notifications.api.views import (
    SmsAudienceListView,
    SmsCampaignListCreateView,
    SmsCampaignRecipientListView,
    SmsEventListView,
    StoreSmsSettingsView,
)


urlpatterns = [
    path(
        "sms-settings/",
        StoreSmsSettingsView.as_view(),
        name="sms-settings",
    ),
    path(
        "sms-events/",
        SmsEventListView.as_view(),
        name="sms-event-list",
    ),
    path(
        "sms-audience/",
        SmsAudienceListView.as_view(),
        name="sms-audience-list",
    ),
    path(
        "sms-campaigns/",
        SmsCampaignListCreateView.as_view(),
        name="sms-campaign-list-create",
    ),
    path(
        "sms-campaigns/<int:campaign_id>/recipients/",
        SmsCampaignRecipientListView.as_view(),
        name="sms-campaign-recipient-list",
    ),
]
