from django.db import models
from stores.models import Store, StoreMembership
from customers.models import Customer
from catalog.models import ProductVariant


class Sale(models.Model):

    class ChannelChoices(models.TextChoices):
        STORE = 'store', 'حضوری'
        INSTAGRAM = 'instagram', 'اینستاگرام'
        WEBSITE = 'website', 'وبسایت'
        REFERRAL = 'referral', 'معرفی توسط دوست'
        OTHER = 'other', 'سایر'

    class PaymentChoices(models.TextChoices):
        CASH = "cash", "نقد"
        CARD = "card", "کارت پوز"
        ONLINE = "online", "آنلاین(کارت به کارت)"
        DIGIPAY = "digipay", "دیجی‌پی"
        MIXED = "mixed", "ترکیبی"

    class StatusChoices(models.TextChoices):
        DRAFT = "draft", "درحال تکمیل"
        COMPLETED = "completed", "تکمیل شده"
        CANCELLED = "cancelled", "کنسل شده"


    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name='sales')
    seller = models.ForeignKey(StoreMembership, on_delete=models.PROTECT)
    customer = models.ForeignKey(Customer,on_delete=models.SET_NULL,null=True,blank=True,related_name="sales")
    channel = models.CharField(max_length=20, choices=ChannelChoices.choices)
    payment_method = models.CharField(max_length=20, choices=PaymentChoices.choices)
    status = models.CharField(max_length=20,choices=StatusChoices.choices,default=StatusChoices.DRAFT)
    sale_number = models.PositiveBigIntegerField(null=True, blank=True)
    total_amount = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    digipay_markup_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
    )
    digipay_markup_amount = models.DecimalField(
        max_digits=12,
        decimal_places=0,
        default=0,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['store', 'sale_number'],
                name='unique_sale_number_per_store',
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(digipay_markup_percent__gte=0)
                    & models.Q(digipay_markup_percent__lte=100)
                ),
                name='sale_digipay_markup_percent_range',
            ),
            models.CheckConstraint(
                condition=models.Q(digipay_markup_amount__gte=0),
                name='sale_digipay_markup_amount_nonnegative',
            ),
        ]
        indexes = [
            models.Index(
                fields=['store', 'status', 'completed_at'],
                name='sale_store_status_done_at_idx',
            ),
        ]

    def __str__(self):
        customer = self.customer

        return (
            f"{self.store.name} | "
            f"{customer}  | "
            f"{self.created_at.strftime('%Y-%m-%d')}"
            )

    @property
    def items_amount(self):
        return self.total_amount - self.digipay_markup_amount



class SaleItem(models.Model):
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey(ProductVariant, on_delete=models.PROTECT,related_name="sale_items")
    quantity = models.PositiveBigIntegerField(default=1)
    unit_price = models.DecimalField(max_digits=12,decimal_places=0)
    unit_cost = models.DecimalField(max_digits=12, decimal_places=0)
    discount = models.DecimalField(max_digits=12, decimal_places=0, default=0)
    final_price = models.DecimalField(max_digits=12, decimal_places=0)
    created_at = models.DateTimeField(auto_now_add=True)


    def __str__(self):
        return f"{self.variant} - {self.quantity}"


class SalePayment(models.Model):

    class MethodChoices(models.TextChoices):
        CASH = "cash", "نقد"
        CARD = "card", "کارت پوز"
        ONLINE = "online", "آنلاین(کارت به کارت)"
        DIGIPAY = "digipay", "دیجی‌پی"

    sale = models.ForeignKey(
        Sale,
        on_delete=models.CASCADE,
        related_name="payments",
    )
    method = models.CharField(max_length=20, choices=MethodChoices.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["sale", "method"],
                name="unique_payment_method_per_sale",
            ),
            models.CheckConstraint(
                condition=models.Q(amount__gt=0),
                name="sale_payment_amount_positive",
            ),
        ]

    def __str__(self):
        return f"Sale {self.sale_id} | {self.method} | {self.amount}"
