import django.core.validators
import django.db.models.deletion
from django.db import migrations, models

class Migration(migrations.Migration):

    dependencies = [
        ("notifications", "0001_add_notification_event"),
        ("stores", "0008_add_notification_email"),
    ]

    operations = [
        migrations.CreateModel(
            name="StoreSmsSettings",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("sale_followup_enabled", models.BooleanField(default=False)),
                (
                    "sale_followup_delay_minutes",
                    models.PositiveIntegerField(
                        default=1440,
                        validators=[
                            django.core.validators.MinValueValidator(5),
                            django.core.validators.MaxValueValidator(43200),
                        ],
                    ),
                ),
                (
                    "sale_followup_message_template",
                    models.CharField(
                        default=(
                            "{customer_name} عزیز، از خرید شما از "
                            "{store_name} متشکریم."
                        ),
                        max_length=500,
                    ),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
                (
                    "store",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="sms_settings",
                        to="stores.store",
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            sale_followup_delay_minutes__gte=5,
                            sale_followup_delay_minutes__lte=43200,
                        ),
                        name="sms_followup_delay_range",
                    ),
                ],
            },
        ),
        migrations.AddField(
            model_name="notificationevent",
            name="provider_message_id",
            field=models.CharField(blank=True, max_length=100),
        ),
        migrations.AddField(
            model_name="notificationevent",
            name="scheduled_for",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AlterField(
            model_name="notificationevent",
            name="event_type",
            field=models.CharField(
                choices=[
                    ("sale_completed", "Sale completed"),
                    ("sale_followup_sms", "Sale follow-up SMS"),
                ],
                max_length=32,
            ),
        ),
        migrations.AlterField(
            model_name="notificationevent",
            name="status",
            field=models.CharField(
                choices=[
                    ("pending", "Pending"),
                    ("sent", "Sent"),
                    ("failed", "Failed"),
                    ("cancelled", "Cancelled"),
                ],
                default="pending",
                max_length=16,
            ),
        ),
        migrations.AddIndex(
            model_name="notificationevent",
            index=models.Index(
                fields=["event_type", "status", "scheduled_for"],
                name="notify_sms_due_idx",
            ),
        ),
    ]
