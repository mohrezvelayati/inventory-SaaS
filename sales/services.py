from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Count, F, Max, OuterRef, Subquery, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from sales.models import Sale, SaleCreditRepayment, SaleItem, SalePayment
from stores.models import Store
from inventory.services import create_inventory_movement
from catalog.models import ProductVariant
from dashboard.cache import schedule_dashboard_cache_invalidation
from notifications.services import (
    cancel_sale_followup_sms_event,
    create_sale_completed_event,
    create_sale_followup_sms_event,
    enqueue_notification_event_after_commit,
)


def _open_credit_sales_for_store(store_id):
    # Sum receipts per invoice first so multiple receipts never multiply its credit.
    repayments = (
        SaleCreditRepayment.objects.filter(sale_id=OuterRef('pk'))
        .values('sale_id')
        .annotate(total=Sum('amount'))
        .values('total')
    )
    return (
        Sale.objects.filter(
            store_id=store_id,
            customer__store_id=store_id,
            status=Sale.StatusChoices.COMPLETED,
            credit_amount__gt=0,
        )
        .annotate(balance=F('credit_amount') - Coalesce(Subquery(repayments), Decimal('0')))
        .filter(balance__gt=0)
    )


def sale_debtors_for_store(store_id):
    return (
        _open_credit_sales_for_store(store_id)
        .values('customer_id', customer_name=F('customer__full_name'))
        .annotate(outstanding_amount=Sum('balance'), open_invoice_count=Count('pk'))
    )


def sale_debt_summary_for_store(store_id):
    return _open_credit_sales_for_store(store_id).aggregate(
        outstanding_amount=Sum('balance', default=Decimal('0')),
        debtor_count=Count('customer_id', distinct=True),
        open_invoice_count=Count('pk'),
    )


### Create empty sale (Draft) ###
@transaction.atomic
def create_sale(*, store, seller, customer=None, channel, payment_method):
    if customer is not None and customer.store_id != store.id:
        raise ValidationError('The selected customer does not belong to this store')

    sale = Sale.objects.create(
        store=store,
        seller=seller,
        customer=customer,
        channel=channel,
        payment_method=payment_method,
        status=Sale.StatusChoices.DRAFT,
        total_amount=0,
    )

    return sale

@transaction.atomic
def delete_draft_sale(*, sale):
    locked_sale = (
        Sale.objects
        .select_for_update()
        .get(pk=sale.pk)
    )

    if locked_sale.status != Sale.StatusChoices.DRAFT:
        raise ValidationError({
            'sale': 'Only draft sales can be deleted.'
        })

    locked_sale.delete()


### Add item to sale ###
@transaction.atomic
def add_sale_item(*, sale, variant, quantity, discount=0):
    sale = Sale.objects.select_for_update().get(pk=sale.pk)

    if sale.status != Sale.StatusChoices.DRAFT:
        raise ValidationError(
           "It is not possible to modify a completed sale."
        )

    if variant.product.store_id != sale.store_id:
        raise ValidationError(
            'The selected variant does not belong to the store of this sale.'
        )

    if quantity <= 0:
        raise ValidationError(
            'The value must be greater than zero.'
        )
    
    # Get the current selling price
    unit_price = variant.sale_price
    unit_cost = variant.purchase_price
    line_subtotal = unit_price * quantity

    if discount < 0:
        raise ValidationError({
            "discount": "Discount cannot be negative."
        })

    if discount > line_subtotal:
        raise ValidationError({
            "discount": "Discount cannot exceed the line subtotal."
        })

    line_total = line_subtotal - discount


    sale_item = SaleItem.objects.create(
        sale=sale,
        variant=variant,
        quantity=quantity,
        unit_price=unit_price,
        unit_cost=unit_cost,
        discount=discount,
        final_price=line_total
    )


    update_sale_total(sale)

    return sale_item


@transaction.atomic
def update_sale_item(*, sale_item, quantity=None, discount=None):
    sale = Sale.objects.select_for_update().get(pk=sale_item.sale_id)

    if sale.status != Sale.StatusChoices.DRAFT:
        raise ValidationError('Only draft sales can be modified.')

    sale_item = SaleItem.objects.select_for_update().get(pk=sale_item.pk, sale_id=sale.id)

    if quantity is None:
        quantity = sale_item.quantity

    if discount is None:
        discount = sale_item.discount

    if quantity <= 0:
        raise ValidationError({
            'quantity': 'Quantity must be greater than zero.'
        })

    if discount < 0:
        raise ValidationError({
            'discount': 'Discount cannot be negative.'
        })

    line_subtotal = sale_item.unit_price * quantity

    if discount > line_subtotal:
        raise ValidationError({
            'discount': 'Discount cannot exceed the line subtotal.'
        })

    sale_item.quantity = quantity
    sale_item.discount = discount
    sale_item.final_price = line_subtotal - discount

    sale_item.save(
        update_fields=[
            'quantity',
            'discount',
            'final_price',
        ]
    )

    update_sale_total(sale)

    return sale_item


@transaction.atomic
def delete_sale_item(*, sale_item):
    sale = Sale.objects.select_for_update().get(pk=sale_item.sale_id)

    if sale.status != Sale.StatusChoices.DRAFT:
        raise ValidationError(
            'Only draft sales can be modified.'
        )

    locked_sale_item = SaleItem.objects.select_for_update().get(
        pk=sale_item.pk,
        sale_id=sale.id,
    )

    locked_sale_item.delete()
    update_sale_total(sale)


### Update sale total amount ###
def update_sale_total(sale):
    total = (
        sale.items.aggregate(
            total = Sum('final_price')
        )["total"]
        or 0
    )

    sale.total_amount = total

    sale.save(update_fields=['total_amount'])

    return total



### Stock Validation ###
def validate_sale_stock(*, required_quantities, locked_variants):
    errors = []

    for requirement in required_quantities:
        variant = locked_variants[requirement['variant_id']]
        requested_quantity = requirement['quantity']
        available_stock = variant.current_stock

        if available_stock < requested_quantity:
            errors.append(
                {
                    "variant": variant.id,
                    "product": variant.product.name,
                    "requested": requested_quantity,
                    "available": available_stock,
                }
            )

    if errors:
        raise ValidationError(
            {
                'stock_error':errors
            }
        )
    
    return True



def prepare_sale_payments(*, sale, items_amount, payments, markup_percent, credit_amount):
    markup_percent = Decimal(markup_percent)

    if credit_amount < 0 or credit_amount != credit_amount.to_integral_value():
        raise ValidationError({'credit_amount': 'Use a non-negative whole toman amount.'})

    if credit_amount and sale.customer_id is None:
        raise ValidationError({'customer': 'A customer is required for a credit sale.'})

    if markup_percent < 0 or markup_percent > 100:
        raise ValidationError({
            'digipay_markup_percent': 'The percentage must be between 0 and 100.'
        })

    if payments is None:
        if credit_amount or sale.payment_method in (
            Sale.PaymentChoices.CREDIT, Sale.PaymentChoices.MIXED,
        ):
            raise ValidationError({
                'payments': 'Provide a payment breakdown for mixed or credit checkout.'
            })

        payment_methods = [sale.payment_method]
        normalized_payments = None
    else:
        normalized_payments = []
        payment_methods = []

        for payment in payments:
            method = payment['method']
            amount = Decimal(payment['amount'])

            if method not in SalePayment.MethodChoices.values:
                raise ValidationError({
                    'payments': f'Unsupported payment method: {method}.'
                })

            if method in payment_methods:
                raise ValidationError({
                    'payments': 'Each payment method can appear only once.'
                })

            if amount <= 0 or amount != amount.quantize(Decimal('1')):
                raise ValidationError({
                    'payments': 'Payment amounts must be positive whole toman amounts.'
                })

            payment_methods.append(method)
            normalized_payments.append({
                'method': method,
                'amount': amount,
            })

    has_digipay = SalePayment.MethodChoices.DIGIPAY in payment_methods

    if has_digipay and sale.customer_id is None:
        raise ValidationError({
            'customer': 'A customer is required for Digipay payments.'
        })

    if markup_percent > 0 and not has_digipay:
        raise ValidationError({
            'digipay_markup_percent': 'A Digipay payment is required to apply this percentage.'
        })

    markup_amount = (
        items_amount * markup_percent / Decimal('100')
    ).quantize(Decimal('1'), rounding=ROUND_HALF_UP)
    total_amount = items_amount + markup_amount

    if credit_amount > total_amount:
        raise ValidationError({'credit_amount': 'Credit cannot exceed the final sale total.'})

    if normalized_payments is None:
        normalized_payments = []
        if total_amount > 0:
            normalized_payments.append({
                'method': sale.payment_method,
                'amount': total_amount,
            })

    payments_total = sum(
        (payment['amount'] for payment in normalized_payments),
        Decimal('0'),
    )

    if payments_total + credit_amount != total_amount:
        raise ValidationError({
            'payments': 'Payments plus credit must equal the final sale total.'
        })

    if credit_amount:
        payment_method = Sale.PaymentChoices.MIXED if normalized_payments else Sale.PaymentChoices.CREDIT
    elif len(normalized_payments) > 1:
        payment_method = Sale.PaymentChoices.MIXED
    elif normalized_payments:
        payment_method = normalized_payments[0]['method']
    else:
        payment_method = sale.payment_method

    return {
        'payments': normalized_payments,
        'payment_method': payment_method,
        'markup_percent': markup_percent,
        'markup_amount': markup_amount,
        'total_amount': total_amount,
    }


### Complete Sale ###
@transaction.atomic
def complete_sale(
    *,
    sale,
    user,
    payments=None,
    digipay_markup_percent=Decimal('0'),
    credit_amount=Decimal('0'),
):
    sale = Sale.objects.select_for_update().get(pk=sale.pk) # Fetch and lock the sale to prevent concurrent completion

    if sale.status != Sale.StatusChoices.DRAFT :
        raise ValidationError(
            "فقط فروش درحال تکمیل می‌تواند تکمیل شود"
        )
    items = sale.items.all()


    if not items.exists():
        raise ValidationError(
            "نمی‌توان فروش خالی را تکمیل کرد"
        )

    items_amount = (
        items.aggregate(total=Sum('final_price'))['total']
        or Decimal('0')
    )
    payment_result = prepare_sale_payments(
        sale=sale,
        items_amount=items_amount,
        payments=payments,
        markup_percent=digipay_markup_percent,
        credit_amount=credit_amount,
    )

    required_quantities = list(
        items.values('variant_id')
        .annotate(quantity=Sum('quantity'))
        .order_by('variant_id')
    )

    variant_ids = [
        row['variant_id']
        for row in required_quantities
    ]


    locked_variants = {
        variant.id: variant
        for variant in (
            ProductVariant.objects
            .select_for_update()
            .select_related('product')
            .filter(id__in=variant_ids)
            .order_by('id')
        )
    }

    
    validate_sale_stock(
        required_quantities=required_quantities,
        locked_variants=locked_variants,
        )

    Store.objects.select_for_update().only('id').get(pk=sale.store_id)
    latest_sale_number = (
        Sale.objects
        .filter(
            store_id=sale.store_id,
            sale_number__isnull=False,
        )
        .aggregate(latest=Max('sale_number'))['latest']
        or 0
    )
    sale.sale_number = latest_sale_number + 1

    # کاهش موجودی
    for item in items:
        create_inventory_movement(
            store=sale.store,
            variant=locked_variants[item.variant_id],
            quantity=-item.quantity,
            movement_type='sale',
            user=user,
            note=f"Sale #{sale.sale_number}",
            invalidate_dashboard=False,
        )

    sale.status = Sale.StatusChoices.COMPLETED
    sale.completed_at = timezone.now()
    sale.payment_method = payment_result['payment_method']
    sale.digipay_markup_percent = payment_result['markup_percent']
    sale.digipay_markup_amount = payment_result['markup_amount']
    sale.total_amount = payment_result['total_amount']
    sale.credit_amount = credit_amount

    sale.save(
        update_fields=[
            'status',
            'sale_number',
            'completed_at',
            'payment_method',
            'digipay_markup_percent',
            'digipay_markup_amount',
            'total_amount',
            'credit_amount',
        ]
    )

    SalePayment.objects.bulk_create([
        SalePayment(
            sale=sale,
            method=payment['method'],
            amount=payment['amount'],
        )
        for payment in payment_result['payments']
    ])

    event = create_sale_completed_event(sale=sale)

    if event is not None:
        enqueue_notification_event_after_commit(
            event=event,
        )

    create_sale_followup_sms_event(sale=sale)

    schedule_dashboard_cache_invalidation(sale.store_id)

    return sale


@transaction.atomic
def record_credit_repayment(*, sale, user, method, amount, request_id):
    sale = Sale.objects.select_for_update().get(pk=sale.pk, store_id=sale.store_id)

    try:
        existing = sale.credit_repayments.get(request_id=request_id)
    except SaleCreditRepayment.DoesNotExist:
        pass
    else:
        if existing.amount != amount or existing.method != method:
            raise ValidationError({'request_id': 'This request ID was used for a different repayment.'})
        return existing, False

    if sale.status != Sale.StatusChoices.COMPLETED or not sale.credit_amount:
        raise ValidationError({'sale': 'Only completed credit sales can accept repayments.'})

    if method not in SaleCreditRepayment.MethodChoices.values:
        raise ValidationError({'method': 'Unsupported repayment method.'})

    if amount <= 0 or amount != amount.to_integral_value():
        raise ValidationError({'amount': 'Use a positive whole toman amount.'})

    repaid = sale.credit_repayments.aggregate(total=Sum('amount', default=Decimal('0')))['total']
    if amount > sale.credit_amount - repaid:
        raise ValidationError({'amount': 'Repayment cannot exceed the outstanding amount.'})

    repayment = sale.credit_repayments.create(
        recorded_by=user,
        method=method,
        amount=amount,
        request_id=request_id,
    )
    return repayment, True



### Cancel Sale ###
@transaction.atomic
def cancel_sale(*, sale, user):
    sale = Sale.objects.select_for_update().get(pk=sale.pk)
    if sale.status != Sale.StatusChoices.COMPLETED:
        raise ValidationError("فقط فروش تکمیل شده قابل کنسل شدن است")
    for item in sale.items.all():
        create_inventory_movement(
            store=sale.store,
            variant=item.variant,
            quantity=item.quantity,
            movement_type='adjustment',
            user=user,
            note=f"Cancellation of Sale #{sale.sale_number or sale.id}",
            invalidate_dashboard=False,
        )
    sale.status = Sale.StatusChoices.CANCELLED
    sale.save(update_fields=['status'])

    cancel_sale_followup_sms_event(sale=sale)

    schedule_dashboard_cache_invalidation(sale.store_id)

    return sale
