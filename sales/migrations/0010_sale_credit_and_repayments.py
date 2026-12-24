import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('sales', '0009_sale_payments_and_digipay_markup'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='sale',
            name='credit_amount',
            field=models.DecimalField(decimal_places=0, default=0, max_digits=12),
        ),
        migrations.AlterField(
            model_name='sale',
            name='payment_method',
            field=models.CharField(choices=[
                ('cash', 'نقد'), ('card', 'کارت پوز'), ('online', 'آنلاین(کارت به کارت)'),
                ('digipay', 'دیجی‌پی'), ('credit', 'نسیه'), ('mixed', 'ترکیبی'),
            ], max_length=20),
        ),
        migrations.AddConstraint(
            model_name='sale',
            constraint=models.CheckConstraint(
                condition=models.Q(credit_amount__gte=0, credit_amount__lte=models.F('total_amount'))
                | models.Q(credit_amount=0),
                name='sale_credit_amount_range',
            ),
        ),
        migrations.AddConstraint(
            model_name='sale',
            constraint=models.CheckConstraint(
                condition=models.Q(credit_amount=0) | models.Q(customer__isnull=False),
                name='sale_credit_requires_customer',
            ),
        ),
        migrations.CreateModel(
            name='SaleCreditRepayment',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('method', models.CharField(choices=[('cash', 'نقد'), ('card', 'کارت پوز'), ('online', 'کارت به کارت')], max_length=20)),
                ('amount', models.DecimalField(decimal_places=0, max_digits=12)),
                ('request_id', models.UUIDField()),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('recorded_by', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, to=settings.AUTH_USER_MODEL)),
                ('sale', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='credit_repayments', to='sales.sale')),
            ],
            options={
                'constraints': [
                    models.UniqueConstraint(fields=('sale', 'request_id'), name='unique_sale_credit_repayment_request'),
                    models.CheckConstraint(
                        condition=models.Q(amount__gt=0),
                        name='sale_credit_repayment_positive',
                    ),
                ],
            },
        ),
    ]
