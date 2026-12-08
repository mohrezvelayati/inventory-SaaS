from decimal import Decimal

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework import status

from sales.models import Sale, SalePayment
from tests.factories import (
    authenticated_client,
    create_customer,
    create_product,
    create_sale,
    create_store,
    create_user,
    create_variant,
)


class SalePaymentTests(TestCase):
    def setUp(self):
        self.user = create_user()
        self.store, self.membership = create_store(self.user)
        self.client = authenticated_client(self.user)
        self.customer = create_customer(self.store)
        self.product = create_product(self.store)
        self.variant = create_variant(
            self.product,
            current_stock=5,
            sale_price=Decimal('12000000'),
        )

    def create_draft_with_item(self, *, customer=None, payment_method='card'):
        sale = create_sale(
            self.store,
            self.membership,
            customer=customer,
            payment_method=payment_method,
        )
        response = self.client.post(
            f'/api/v1/sales/{sale.id}/items/',
            {
                'variant': self.variant.id,
                'quantity': 1,
            },
            format='json',
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        return sale

    def test_split_digipay_payment_records_markup_and_both_amounts(self):
        sale = self.create_draft_with_item(customer=self.customer)

        response = self.client.post(
            f'/api/v1/sales/{sale.id}/complete/',
            {
                'digipay_markup_percent': '5.00',
                'payments': [
                    {'method': 'digipay', 'amount': '10000000'},
                    {'method': 'cash', 'amount': '2600000'},
                ],
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        sale.refresh_from_db()
        self.variant.refresh_from_db()

        self.assertEqual(sale.status, Sale.StatusChoices.COMPLETED)
        self.assertEqual(sale.payment_method, Sale.PaymentChoices.MIXED)
        self.assertEqual(sale.digipay_markup_percent, Decimal('5.00'))
        self.assertEqual(sale.digipay_markup_amount, Decimal('600000'))
        self.assertEqual(sale.total_amount, Decimal('12600000'))
        self.assertEqual(self.variant.current_stock, 4)
        self.assertEqual(
            {
                payment.method: payment.amount
                for payment in sale.payments.all()
            },
            {
                SalePayment.MethodChoices.DIGIPAY: Decimal('10000000'),
                SalePayment.MethodChoices.CASH: Decimal('2600000'),
            },
        )

        detail_response = self.client.get(f'/api/v1/sales/{sale.id}/')

        self.assertEqual(detail_response.status_code, status.HTTP_200_OK)
        self.assertEqual(detail_response.data['items_amount'], '12000000')
        self.assertEqual(
            detail_response.data['digipay_markup_percent'],
            '5.00',
        )
        self.assertEqual(
            detail_response.data['digipay_markup_amount'],
            '600000',
        )
        self.assertEqual(detail_response.data['total_amount'], '12600000')
        self.assertEqual(detail_response.data['payment_method'], 'mixed')
        self.assertEqual(len(detail_response.data['payments']), 2)

    def test_legacy_single_payment_checkout_remains_supported(self):
        sale = self.create_draft_with_item(payment_method='card')

        response = self.client.post(
            f'/api/v1/sales/{sale.id}/complete/',
            {},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payment = SalePayment.objects.get(sale=sale)
        self.assertEqual(payment.method, SalePayment.MethodChoices.CARD)
        self.assertEqual(payment.amount, Decimal('12000000'))

    def test_payment_total_must_match_total_with_markup(self):
        sale = self.create_draft_with_item(customer=self.customer)

        response = self.client.post(
            f'/api/v1/sales/{sale.id}/complete/',
            {
                'digipay_markup_percent': '5.00',
                'payments': [
                    {'method': 'digipay', 'amount': '10000000'},
                    {'method': 'cash', 'amount': '2000000'},
                ],
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('payments', response.data)
        sale.refresh_from_db()
        self.variant.refresh_from_db()
        self.assertEqual(sale.status, Sale.StatusChoices.DRAFT)
        self.assertEqual(sale.total_amount, Decimal('12000000'))
        self.assertEqual(sale.digipay_markup_amount, Decimal('0'))
        self.assertEqual(self.variant.current_stock, 5)
        self.assertFalse(SalePayment.objects.filter(sale=sale).exists())

    def test_digipay_payment_requires_customer(self):
        sale = self.create_draft_with_item()

        response = self.client.post(
            f'/api/v1/sales/{sale.id}/complete/',
            {
                'payments': [
                    {'method': 'digipay', 'amount': '12000000'},
                ],
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('customer', response.data)
        self.assertFalse(SalePayment.objects.filter(sale=sale).exists())

    def test_markup_requires_a_digipay_payment(self):
        sale = self.create_draft_with_item()

        response = self.client.post(
            f'/api/v1/sales/{sale.id}/complete/',
            {
                'digipay_markup_percent': '5.00',
                'payments': [
                    {'method': 'cash', 'amount': '12600000'},
                ],
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('digipay_markup_percent', response.data)
        self.assertFalse(SalePayment.objects.filter(sale=sale).exists())

    def test_duplicate_payment_methods_are_rejected(self):
        sale = self.create_draft_with_item()

        response = self.client.post(
            f'/api/v1/sales/{sale.id}/complete/',
            {
                'payments': [
                    {'method': 'cash', 'amount': '6000000'},
                    {'method': 'cash', 'amount': '6000000'},
                ],
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('payments', response.data)
        self.assertFalse(SalePayment.objects.filter(sale=sale).exists())

    def test_stock_failure_does_not_store_payments_or_markup(self):
        sale = self.create_draft_with_item(customer=self.customer)
        self.variant.current_stock = 0
        self.variant.save(update_fields=['current_stock'])

        response = self.client.post(
            f'/api/v1/sales/{sale.id}/complete/',
            {
                'digipay_markup_percent': '5.00',
                'payments': [
                    {'method': 'digipay', 'amount': '10000000'},
                    {'method': 'cash', 'amount': '2600000'},
                ],
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        sale.refresh_from_db()
        self.assertEqual(sale.status, Sale.StatusChoices.DRAFT)
        self.assertEqual(sale.digipay_markup_percent, Decimal('0'))
        self.assertEqual(sale.digipay_markup_amount, Decimal('0'))
        self.assertFalse(SalePayment.objects.filter(sale=sale).exists())

    def test_cancelling_sale_keeps_payment_audit(self):
        sale = self.create_draft_with_item(customer=self.customer)
        complete_response = self.client.post(
            f'/api/v1/sales/{sale.id}/complete/',
            {
                'payments': [
                    {'method': 'digipay', 'amount': '10000000'},
                    {'method': 'cash', 'amount': '2000000'},
                ],
            },
            format='json',
        )
        self.assertEqual(complete_response.status_code, status.HTTP_200_OK)

        cancel_response = self.client.post(
            f'/api/v1/sales/{sale.id}/cancel/',
            {},
            format='json',
        )

        self.assertEqual(cancel_response.status_code, status.HTTP_200_OK)
        self.assertEqual(SalePayment.objects.filter(sale=sale).count(), 2)

    def test_sale_list_prefetches_payments(self):
        first_sale = self.create_draft_with_item()
        first_response = self.client.post(
            f'/api/v1/sales/{first_sale.id}/complete/',
            {},
            format='json',
        )
        self.assertEqual(first_response.status_code, status.HTTP_200_OK)

        with CaptureQueriesContext(connection) as first_queries:
            list_response = self.client.get('/api/v1/sales/')
            self.assertEqual(list_response.status_code, status.HTTP_200_OK)

        second_sale = self.create_draft_with_item()
        second_response = self.client.post(
            f'/api/v1/sales/{second_sale.id}/complete/',
            {},
            format='json',
        )
        self.assertEqual(second_response.status_code, status.HTTP_200_OK)

        with CaptureQueriesContext(connection) as second_queries:
            list_response = self.client.get('/api/v1/sales/')
            self.assertEqual(list_response.status_code, status.HTTP_200_OK)

        self.assertEqual(len(first_queries), len(second_queries))
