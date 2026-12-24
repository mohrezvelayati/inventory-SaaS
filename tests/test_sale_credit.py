from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination

from inventory.models import InventoryMovement
from sales.models import Sale
from sales.services import complete_sale, record_credit_repayment
from stores.models import StoreMembership
from tests.factories import (
    authenticated_client, create_customer, create_product, create_sale,
    create_sale_item, create_store, create_user, create_variant, grant_permission,
)


class CreditSaleTests(TestCase):
    debtors_url = '/api/v1/sales/debtors/'
    debt_summary_url = '/api/v1/sales/debtors/summary/'

    @classmethod
    def setUpTestData(cls):
        cls.store, cls.membership = create_store()
        cls.customer = create_customer(cls.store)
        cls.variant = create_variant(
            create_product(cls.store), sale_price=7000000, current_stock=3,
        )

    def setUp(self):
        self.client = authenticated_client(self.membership.user)
        self.sale = create_sale(self.store, self.membership, customer=self.customer)
        create_sale_item(self.sale, self.variant)
        self.sale_url = f'/api/v1/sales/{self.sale.pk}/'
        self.repayments_url = f'{self.sale_url}credit-repayments/'

    def checkout(self, **overrides):
        return self.client.post(f'{self.sale_url}complete/', {
            'credit_amount': '2000000',
            'payments': [{'method': 'cash', 'amount': '5000000'}],
            **overrides,
        }, format='json')

    def repay(self, amount, *, request_id=None, method='card'):
        return self.client.post(self.repayments_url, {
            'method': method, 'amount': amount, 'request_id': str(request_id or uuid4()),
        }, format='json')

    def test_credit_sale_deducts_stock_and_records_only_received_payment(self):
        response = self.checkout()
        self.assertEqual(response.status_code, status.HTTP_200_OK, response.data)
        data = self.client.get(self.sale_url).data
        self.assertEqual(data['status'], 'completed')
        self.assertEqual(data['payment_method'], 'mixed')
        self.assertEqual(data['total_amount'], '7000000')
        self.assertEqual(data['paid_amount'], '5000000')
        self.assertEqual(data['credit_amount'], '2000000')
        self.assertEqual(data['outstanding_amount'], '2000000')
        self.assertEqual([row['method'] for row in data['payments']], ['cash'])
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.current_stock, 2)

    def test_full_credit_requires_no_payment_rows(self):
        self.assertEqual(self.checkout(credit_amount='7000000', payments=[]).status_code, 200)
        sale = self.client.get(self.sale_url).data
        self.assertEqual(sale['payment_method'], 'credit')
        self.assertEqual(sale['payments'], [])
        self.assertEqual(sale['paid_amount'], '0')
        self.assertEqual(sale['outstanding_amount'], '7000000')

    def test_digipay_card_and_credit_share_total_after_markup(self):
        response = self.checkout(digipay_markup_percent='5.00', payments=[
            {'method': 'digipay', 'amount': '4000000'},
            {'method': 'card', 'amount': '1350000'},
        ])
        self.assertEqual(response.status_code, 200, response.data)
        sale = self.client.get(self.sale_url).data
        self.assertEqual(sale['total_amount'], '7350000')
        self.assertEqual(sale['paid_amount'], '5350000')
        self.assertEqual(sale['outstanding_amount'], '2000000')
        self.assertEqual(sale['digipay_markup_amount'], '350000')

    def test_mismatch_and_missing_customer_do_not_complete_the_sale(self):
        response = self.checkout(credit_amount='1000000')
        self.assertEqual(response.status_code, 400)
        self.assertIn('payments', response.data)
        self.sale.customer = None
        self.sale.save(update_fields=['customer'])
        response = self.checkout()
        self.assertEqual(response.status_code, 400)
        self.assertIn('customer', response.data)
        self.sale.refresh_from_db()
        self.assertEqual(self.sale.status, Sale.StatusChoices.DRAFT)
        self.assertFalse(InventoryMovement.objects.exists())

    def test_repay_in_parts_without_changing_stock_or_checkout_breakdown(self):
        self.assertEqual(self.checkout().status_code, 200)
        open_url = f'/api/v1/sales/?outstanding=true&customer_id={self.customer.pk}'
        self.assertEqual(self.client.get(open_url).data['count'], 1)
        request_id = uuid4()
        first = self.repay('500000', request_id=request_id)
        self.assertEqual(first.status_code, 201, first.data)
        replay = self.repay('500000', request_id=request_id)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.data['id'], first.data['id'])
        self.assertEqual(self.repay('700000', request_id=request_id).status_code, 400)
        self.assertEqual(self.repay('1500001').status_code, 400)
        self.assertEqual(self.repay('1500000', method='digipay').status_code, 400)
        self.assertEqual(self.repay('1500000').status_code, 201)
        self.assertEqual(self.repay('1').status_code, 400)
        self.assertEqual(self.client.get(self.repayments_url).data['count'], 2)
        self.assertEqual(self.client.get(open_url).data['count'], 0)
        self.assertEqual(self.client.get(self.debtors_url).data['count'], 0)
        self.assertEqual(self.client.get(self.debt_summary_url).data, {
            'outstanding_amount': '0', 'debtor_count': 0, 'open_invoice_count': 0,
        })
        sale = self.client.get(self.sale_url).data
        self.assertEqual(sale['paid_amount'], '7000000')
        self.assertEqual(sale['credit_amount'], '2000000')
        self.assertEqual(sale['repaid_amount'], '2000000')
        self.assertEqual(sale['outstanding_amount'], '0')
        self.assertEqual(sale['payments'][0]['amount'], '5000000')
        self.assertEqual(InventoryMovement.objects.count(), 1)

    def test_cancel_closes_balance_but_retains_repayment_history(self):
        self.assertEqual(self.checkout().status_code, 200)
        self.assertEqual(self.repay('500000').status_code, 201)
        self.assertEqual(self.client.post(f'{self.sale_url}cancel/').status_code, 200)
        self.assertEqual(self.client.get(self.sale_url).data['outstanding_amount'], '0')
        self.assertEqual(self.client.get(self.repayments_url).data['count'], 1)
        self.assertEqual(self.repay('500000').status_code, 400)
        self.assertEqual(self.client.get('/api/v1/sales/?outstanding=true').data['count'], 0)
        self.assertEqual(self.client.get(self.debtors_url).data['count'], 0)
        self.variant.refresh_from_db()
        self.assertEqual(self.variant.current_stock, 3)

    def test_customer_cannot_be_deleted_from_credit_history(self):
        self.assertEqual(self.checkout().status_code, 200)
        response = self.client.delete(f'/api/v1/customers/{self.customer.pk}/')
        self.assertEqual(response.status_code, 400)
        self.assertIn('customer', response.data)

    def test_repayment_requires_sale_write_permission_and_tenant_ownership(self):
        self.assertEqual(self.checkout().status_code, 200)
        _, outside = create_store()
        payload = {'method': 'cash', 'amount': '1', 'request_id': str(uuid4())}
        outside_client = authenticated_client(outside.user)
        self.assertEqual(outside_client.get(self.repayments_url).status_code, 404)
        self.assertEqual(outside_client.post(self.repayments_url, payload, format='json').status_code, 404)
        user = create_user()
        membership = StoreMembership.objects.create(store=self.store, user=user, role='seller')
        grant_permission(membership, 'view_sales')
        viewer = authenticated_client(user)
        self.assertEqual(viewer.get(self.repayments_url).status_code, 200)
        self.assertEqual(viewer.post(self.repayments_url, payload, format='json').status_code, 403)

    def test_debtors_are_grouped_by_customer_after_subtracting_each_receipt(self):
        self.assertEqual(self.checkout().status_code, 200)
        self.assertEqual(self.repay('200000').status_code, 201)
        self.assertEqual(self.repay('300000').status_code, 201)
        second_customer = create_customer(self.store, full_name=self.customer.full_name)
        for customer in (self.customer, second_customer):
            sale = create_sale(self.store, self.membership, customer=customer)
            create_sale_item(sale, self.variant)
            complete_sale(
                sale=sale,
                user=self.membership.user,
                credit_amount=Decimal('2000000'),
                payments=[{'method': 'cash', 'amount': Decimal('5000000')}],
            )

        response = self.client.get(self.debtors_url)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['count'], 2)
        self.assertEqual(response.data['results'], [
            {
                'customer_id': self.customer.pk,
                'customer_name': self.customer.full_name,
                'outstanding_amount': '3500000',
                'open_invoice_count': 2,
            },
            {
                'customer_id': second_customer.pk,
                'customer_name': second_customer.full_name,
                'outstanding_amount': '2000000',
                'open_invoice_count': 1,
            },
        ])

        with patch.object(PageNumberPagination, 'page_size', 1):
            page = self.client.get(self.debtors_url)
            self.assertEqual(len(page.data['results']), 1)
            summary = self.client.get(self.debt_summary_url)
        self.assertEqual(summary.status_code, 200, summary.data)
        self.assertEqual(summary.data, {
            'outstanding_amount': '5500000',
            'debtor_count': 2,
            'open_invoice_count': 3,
        })

    def test_debtor_list_keeps_sales_permission_and_store_scope(self):
        self.assertEqual(self.checkout().status_code, 200)
        _, outside = create_store()
        outside_response = authenticated_client(outside.user).get(self.debtors_url)
        self.assertEqual(outside_response.status_code, 200)
        self.assertEqual(outside_response.data['count'], 0)
        self.assertEqual(authenticated_client(outside.user).get(self.debt_summary_url).data, {
            'outstanding_amount': '0', 'debtor_count': 0, 'open_invoice_count': 0,
        })

        user = create_user()
        membership = StoreMembership.objects.create(store=self.store, user=user, role='seller')
        grant_permission(membership, 'manage_customers')
        client = authenticated_client(user)
        self.assertEqual(client.get(self.debtors_url).status_code, 403)
        self.assertEqual(client.get(self.debt_summary_url).status_code, 403)

        grant_permission(membership, 'view_sales')
        response = client.get(self.debtors_url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['results'][0]['customer_id'], self.customer.pk)
        self.assertNotIn('phone_number', response.data['results'][0])


class ConcurrentRepaymentTests(TransactionTestCase):
    def test_only_one_repayment_can_consume_the_same_balance(self):
        store, membership = create_store()
        sale = create_sale(store, membership, customer=create_customer(store))
        variant = create_variant(create_product(store), current_stock=1)
        create_sale_item(sale, variant)
        complete_sale(sale=sale, user=membership.user, credit_amount=Decimal('1000'), payments=[])
        barrier = Barrier(2, timeout=5)

        def repay():
            close_old_connections()
            try:
                barrier.wait()
                record_credit_repayment(
                    sale=sale, user=membership.user, method='cash',
                    amount=Decimal('1000'), request_id=uuid4(),
                )
                return 'recorded'
            except ValidationError:
                return 'rejected'
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: repay(), range(2)))
        self.assertCountEqual(results, ['recorded', 'rejected'])
        self.assertEqual(sale.credit_repayments.count(), 1)
