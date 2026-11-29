from decimal import Decimal
from io import BytesIO
from tempfile import TemporaryDirectory
from threading import Barrier, Thread

from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework import status

from catalog.models import Product
from customers.models import Customer
from sales.models import Sale
from stores.models import Store, StoreMembership
from tests.factories import (
    authenticated_client,
    create_category,
    create_customer,
    create_product,
    create_sale,
    create_sale_item,
    create_store,
    create_user,
    create_variant,
    create_wanted_product,
    grant_permission,
)
from users.models import User
from wanted.models import WantedCustomerRequest, WantedProduct
from wanted.services import create_wanted


def create_uploaded_image(name='product.png'):
    image_data = BytesIO()
    Image.new('RGB', (2, 2), color='red').save(image_data, format='PNG')
    return SimpleUploadedFile(
        name,
        image_data.getvalue(),
        content_type='image/png',
    )


class CatalogApiTests(TestCase):
    def setUp(self):
        self.media_directory = TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        self.media_settings = override_settings(
            MEDIA_ROOT=self.media_directory.name,
        )
        self.media_settings.enable()
        self.addCleanup(self.media_settings.disable)

        self.user = create_user()
        self.store, _ = create_store(self.user)
        self.client = authenticated_client(self.user)
        self.category = create_category(self.store, name='Shoes')

    def test_product_list_without_stock_filter_returns_all_products(self):
        stocks = [0, 1, 5]
        products = []
        for stock in stocks:
            product = create_product(self.store)
            create_variant(product, current_stock=stock)
            products.append(product)

        response = self.client.get('/api/v1/catalog/products/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 3)
        self.assertCountEqual(
            [item['id'] for item in response.data['results']],
            [product.id for product in products],
        )

    def test_product_list_returns_variant_details_for_frontend(self):
        product = create_product(self.store, name='Frontend Product')
        variant = create_variant(
            product,
            size='42',
            current_stock=7,
            purchase_price=1000,
            sale_price=1500,
        )

        response = self.client.get('/api/v1/catalog/products/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        result = response.data['results'][0]
        self.assertEqual(result['id'], product.id)
        self.assertEqual(
            result['variants'],
            [{
                'id': variant.id,
                'size': '42',
                'without_size': False,
                'purchase_price': '1000',
                'sale_price': '1500',
                'current_stock': 7,
            }],
        )

    def test_product_can_be_created_without_variants(self):
        response = self.client.post(
            '/api/v1/catalog/products/',
            {
                'name': 'Jordan 1 Celadon',
                'description': 'Created before its sizes are known.',
                'categories': [self.category.id],
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['name'], 'Jordan 1 Celadon')
        self.assertEqual(response.data['variants'], [])

    def test_product_can_be_created_with_an_image(self):
        response = self.client.post(
            '/api/v1/catalog/products/',
            {
                'name': 'Jordan 1 Celadon',
                'description': 'Product with an image.',
                'categories': [self.category.id],
                'image': create_uploaded_image(),
            },
            format='multipart',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn('/media/products/', response.data['image'])

        product = Product.objects.get(id=response.data['id'])
        self.assertTrue(product.image.name.startswith('products/'))
        self.assertTrue(product.image.storage.exists(product.image.name))

    def test_image_only_patch_preserves_product_fields_and_categories(self):
        product = create_product(
            self.store,
            name='Original name',
            description='Original description',
            categories=[self.category],
        )

        response = self.client.patch(
            f'/api/v1/catalog/products/{product.id}/',
            {'image': create_uploaded_image('replacement.png')},
            format='multipart',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['name'], 'Original name')
        self.assertEqual(response.data['description'], 'Original description')
        self.assertEqual(response.data['categories'], [self.category.id])
        self.assertIn('/media/products/', response.data['image'])

        product.refresh_from_db()
        self.assertEqual(product.name, 'Original name')
        self.assertEqual(product.description, 'Original description')
        self.assertEqual(
            list(product.category.values_list('id', flat=True)),
            [self.category.id],
        )

    def test_product_image_can_be_cleared(self):
        product = create_product(self.store)
        product.image = create_uploaded_image()
        product.save(update_fields=['image'])
        image_name = product.image.name

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.patch(
                f'/api/v1/catalog/products/{product.id}/',
                {'image': None},
                format='json',
            )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsNone(response.data['image'])

        product.refresh_from_db()
        self.assertFalse(product.image)
        self.assertFalse(product.image.storage.exists(image_name))

    def test_deleting_product_deletes_its_image_after_commit(self):
        product = create_product(self.store)
        product.image = create_uploaded_image()
        product.save(update_fields=['image'])
        image_name = product.image.name
        storage = product.image.storage

        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.delete(
                f'/api/v1/catalog/products/{product.id}/'
            )

        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Product.objects.filter(id=product.id).exists())
        self.assertFalse(storage.exists(image_name))

    def test_product_rejects_a_non_image_upload(self):
        response = self.client.post(
            '/api/v1/catalog/products/',
            {
                'name': 'Invalid image product',
                'image': SimpleUploadedFile(
                    'not-an-image.png',
                    b'not an image',
                    content_type='image/png',
                ),
            },
            format='multipart',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('image', response.data)

    @override_settings(IMAGE_UPLOAD_MAX_SIZE_BYTES=10)
    def test_product_rejects_an_image_over_the_size_limit(self):
        response = self.client.post(
            '/api/v1/catalog/products/',
            {
                'name': 'Oversized image product',
                'image': create_uploaded_image(),
            },
            format='multipart',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('image', response.data)

    def test_variant_size_is_trimmed_and_duplicate_is_field_error(self):
        product = create_product(self.store)
        first_response = self.client.post(
            f'/api/v1/catalog/product/{product.id}/variants/',
            {
                'size': ' 40 ',
                'purchase_price': 1000,
                'sale_price': 1500,
            },
            format='json',
        )
        duplicate_response = self.client.post(
            f'/api/v1/catalog/product/{product.id}/variants/',
            {
                'size': '40',
                'purchase_price': 1100,
                'sale_price': 1600,
            },
            format='json',
        )

        self.assertEqual(first_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(first_response.data['size'], '40')
        self.assertEqual(duplicate_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('size', duplicate_response.data)

    def test_sizeless_variant_can_be_created_only_once(self):
        product = create_product(self.store, name='Watch')

        first_response = self.client.post(
            f'/api/v1/catalog/product/{product.id}/variants/',
            {
                'without_size': True,
                'purchase_price': 1000,
                'sale_price': 1500,
            },
            format='json',
        )
        duplicate_response = self.client.post(
            f'/api/v1/catalog/product/{product.id}/variants/',
            {
                'without_size': True,
                'purchase_price': 1100,
                'sale_price': 1600,
            },
            format='json',
        )

        self.assertEqual(first_response.status_code, status.HTTP_201_CREATED)
        self.assertIsNone(first_response.data['size'])
        self.assertTrue(first_response.data['without_size'])
        self.assertEqual(duplicate_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('size', duplicate_response.data)
        self.assertEqual(product.variants.count(), 1)

    def test_variant_requires_size_or_without_size(self):
        product = create_product(self.store)

        response = self.client.post(
            f'/api/v1/catalog/product/{product.id}/variants/',
            {
                'purchase_price': 1000,
                'sale_price': 1500,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('size', response.data)

    def test_blank_variant_size_is_field_error(self):
        product = create_product(self.store)

        response = self.client.post(
            f'/api/v1/catalog/product/{product.id}/variants/',
            {
                'size': '   ',
                'purchase_price': 1000,
                'sale_price': 1500,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('size', response.data)

    def test_variant_cannot_be_created_for_another_store_product(self):
        other_store, _ = create_store()
        other_product = create_product(other_store)

        response = self.client.post(
            f'/api/v1/catalog/product/{other_product.id}/variants/',
            {
                'size': '40',
                'purchase_price': 1000,
                'sale_price': 1500,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_stock_filters_classify_products(self):
        products = {}
        for label, stock in [('out', 0), ('low', 1), ('in', 5)]:
            product = create_product(self.store, name=label)
            create_variant(product, current_stock=stock)
            products[label] = product

        cases = {
            'out_of_stock': products['out'].id,
            'low_stock': products['low'].id,
            'in_stock': products['in'].id,
        }
        for stock_status, expected_id in cases.items():
            with self.subTest(stock_status=stock_status):
                response = self.client.get(
                    '/api/v1/catalog/products/',
                    {'stock_status': stock_status},
                )
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual(response.data['count'], 1)
                self.assertEqual(response.data['results'][0]['id'], expected_id)

    def test_product_search_and_category_filter(self):
        matching = create_product(
            self.store,
            name='Blue Sneaker',
            categories=[self.category],
        )
        create_product(self.store, name='Black Shirt')

        response = self.client.get(
            '/api/v1/catalog/products/',
            {'search': 'sneak', 'category_id': self.category.id},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['id'], matching.id)

    def test_product_filter_by_variant_size(self):
        size_40 = create_product(self.store, name='Sneaker 40')
        create_variant(size_40, size='40', current_stock=2)
        size_41 = create_product(self.store, name='Sneaker 41')
        create_variant(size_41, size='41', current_stock=2)
        create_product(self.store, name='No Variant')

        response = self.client.get(
            '/api/v1/catalog/products/',
            {'size': '40'},
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['id'], size_40.id)

        empty_response = self.client.get(
            '/api/v1/catalog/products/',
            {'size': '99'},
        )
        self.assertEqual(empty_response.data['count'], 0)

    def test_invalid_stock_status_is_rejected(self):
        response = self.client.get(
            '/api/v1/catalog/products/?stock_status=unknown'
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_product_ordering_is_whitelisted(self):
        first = create_product(self.store, name='Zulu')
        second = create_product(self.store, name='Alpha')

        response = self.client.get('/api/v1/catalog/products/', {'ordering': 'name'})
        invalid_response = self.client.get('/api/v1/catalog/products/', {'ordering': 'price'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = [item['id'] for item in response.data['results']]
        self.assertLess(ids.index(second.id), ids.index(first.id))
        self.assertEqual(invalid_response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_product_cannot_reference_category_from_another_store(self):
        other_store, _ = create_store()
        other_category = create_category(other_store)

        response = self.client.post(
            '/api/v1/catalog/products/',
            {
                'name': 'Cross Store Product',
                'description': '',
                'categories': [other_category.id],
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_variant_update_cannot_change_current_stock(self):
        product = create_product(self.store)
        variant = create_variant(product, current_stock=7)

        response = self.client.put(
            f'/api/v1/catalog/variants/{variant.id}/',
            {
                'size': 'Updated',
                'purchase_price': 600,
                'sale_price': 1200,
                'current_stock': 999,
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        variant.refresh_from_db()
        self.assertEqual(variant.current_stock, 7)
        self.assertEqual(variant.size, 'Updated')

    def test_variant_list_is_tenant_scoped(self):
        own_product = create_product(self.store)
        own_variant = create_variant(own_product)
        other_store, _ = create_store()
        other_variant = create_variant(create_product(other_store))

        response = self.client.get('/api/v1/catalog/variants/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = [item['id'] for item in response.data['results']]
        self.assertIn(own_variant.id, ids)
        self.assertNotIn(other_variant.id, ids)

    def test_all_variant_sale_prices_can_be_updated_without_changing_old_sales(self):
        product = create_product(
            self.store,
            name='Jordan 1 Celadon',
        )
        size_40 = create_variant(
            product,
            size='40',
            purchase_price=3000000,
            sale_price=5000000,
        )
        size_41 = create_variant(
            product,
            size='41',
            purchase_price=3200000,
            sale_price=5200000,
        )

        membership = self.user.memberships.get()
        completed_sale = create_sale(
            self.store,
            membership,
            status=Sale.StatusChoices.COMPLETED,
            total_amount=5000000,
        )
        old_sale_item = create_sale_item(
            completed_sale,
            size_40,
            unit_price=Decimal('5000000'),
            final_price=Decimal('5000000'),
        )

        response = self.client.patch(
            f'/api/v1/catalog/products/{product.id}/prices/',
            {'sale_price': 5800000},
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)

        size_40.refresh_from_db()
        size_41.refresh_from_db()
        old_sale_item.refresh_from_db()

        self.assertEqual(size_40.sale_price, Decimal('5800000'))
        self.assertEqual(size_41.sale_price, Decimal('5800000'))

        self.assertEqual(size_40.purchase_price, Decimal('3000000'))
        self.assertEqual(size_41.purchase_price, Decimal('3200000'))

        self.assertEqual(
            old_sale_item.unit_price,
            Decimal('5000000'),
        )
        self.assertEqual(
            old_sale_item.final_price,
            Decimal('5000000'),
        )

    def test_product_sale_price_cannot_be_updated_from_another_store(self):
        other_store, _ = create_store()
        other_product = create_product(other_store)
        other_variant = create_variant(
            other_product,
            sale_price=5000000,
        )

        response = self.client.patch(
            f'/api/v1/catalog/products/{other_product.id}/prices/',
            {'sale_price': 5800000},
            format='json',
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_404_NOT_FOUND,
        )

        other_variant.refresh_from_db()
        self.assertEqual(
            other_variant.sale_price,
            Decimal('5000000'),
        )

    def test_product_sale_price_requires_manage_catalog_permission(self):
        seller = create_user()
        store, _ = create_store(
            seller,
            role=StoreMembership.RoleChoices.SELLER,
        )
        product = create_product(store)
        variant = create_variant(
            product,
            sale_price=5000000,
        )
        seller_client = authenticated_client(seller)

        response = seller_client.patch(
            f'/api/v1/catalog/products/{product.id}/prices/',
            {'sale_price': 5800000},
            format='json',
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_403_FORBIDDEN,
        )

        variant.refresh_from_db()
        self.assertEqual(
            variant.sale_price,
            Decimal('5000000'),
        )

    def test_product_without_variants_cannot_have_bulk_sale_price_updated(self):
        product = create_product(self.store)

        response = self.client.patch(
            f'/api/v1/catalog/products/{product.id}/prices/',
            {'sale_price': 5800000},
            format='json',
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertIn('sale_price', response.data)

    def test_product_sale_price_cannot_be_negative(self):
        product = create_product(self.store)
        variant = create_variant(
            product,
            sale_price=5000000,
        )

        response = self.client.patch(
            f'/api/v1/catalog/products/{product.id}/prices/',
            {'sale_price': -1},
            format='json',
        )

        self.assertEqual(
            response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        variant.refresh_from_db()
        self.assertEqual(
            variant.sale_price,
            Decimal('5000000'),
        )


class CustomerApiTests(TestCase):
    def setUp(self):
        self.user = create_user()
        self.store, _ = create_store(self.user)
        self.client = authenticated_client(self.user)

    def test_customer_crud(self):
        create_response = self.client.post(
            '/api/v1/customers/',
            {
                'full_name': 'Customer',
                'phone_number': '09111111111',
                'gender': 'male',
                'age': 30,
                'sms_consent': False,
            },
            format='json',
        )
        self.assertEqual(create_response.status_code, status.HTTP_201_CREATED)
        customer_id = create_response.data['id']
        self.assertEqual(create_response.data['gender'], 'male')
        self.assertEqual(create_response.data['age'], 30)
        self.assertTrue(create_response.data['sms_consent'])

        update_response = self.client.patch(
            f'/api/v1/customers/{customer_id}/',
            {
                'full_name': 'Updated Customer',
                'gender': 'female',
                'age': 31,
                'sms_consent': False,
            },
            format='json',
        )
        self.assertEqual(update_response.status_code, status.HTTP_200_OK)
        self.assertEqual(update_response.data['full_name'], 'Updated Customer')
        self.assertEqual(update_response.data['gender'], 'female')
        self.assertEqual(update_response.data['age'], 31)
        self.assertTrue(update_response.data['sms_consent'])

        delete_response = self.client.delete(
            f'/api/v1/customers/{customer_id}/'
        )
        self.assertEqual(delete_response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Customer.objects.filter(pk=customer_id).exists())

    def test_manage_wanted_can_read_customer_picker_but_cannot_create(self):
        wanted_user = create_user()
        membership = StoreMembership.objects.create(
            store=self.store,
            user=wanted_user,
            role=StoreMembership.RoleChoices.ADMIN,
        )
        grant_permission(membership, 'manage_wanted')
        client = authenticated_client(wanted_user)
        customer = create_customer(self.store)
        other_store, _ = create_store()
        create_customer(other_store)

        list_response = client.get('/api/v1/customers/')
        create_response = client.post(
            '/api/v1/customers/',
            {
                'full_name': 'Not Allowed',
                'phone_number': '09119999999',
                'gender': 'male',
            },
            format='json',
        )

        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(list_response.data['count'], 1)
        self.assertEqual(list_response.data['results'][0]['id'], customer.id)
        self.assertEqual(create_response.status_code, status.HTTP_403_FORBIDDEN)

    def test_phone_is_unique_within_store_but_not_globally(self):
        phone = '09222222222'
        create_customer(self.store, phone_number=phone)

        duplicate_response = self.client.post(
            '/api/v1/customers/',
            {'full_name': 'Duplicate', 'phone_number': phone, 'gender': 'female'},
            format='json',
        )
        self.assertEqual(
            duplicate_response.status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        other_store, _ = create_store()
        customer = create_customer(other_store, phone_number=phone)
        self.assertEqual(customer.phone_number, phone)

    def test_customer_search_matches_name_or_phone(self):
        matching = create_customer(
            self.store,
            full_name='Sara Ahmadi',
            phone_number='09123456789',
        )
        create_customer(self.store, full_name='Reza Karimi')

        for search in ['sara', '4567']:
            with self.subTest(search=search):
                response = self.client.get('/api/v1/customers/', {'search': search})
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual(response.data['count'], 1)
                self.assertEqual(response.data['results'][0]['id'], matching.id)

    def test_customer_filters_gender_and_age(self):
        create_customer(self.store, full_name='Ali', gender='male', age=30)
        create_customer(self.store, full_name='Sara', gender='female', age=30)
        create_customer(self.store, full_name='Reza', gender='male', age=40)
        create_customer(self.store, full_name='Nina', gender='female', age=25)

        male = self.client.get('/api/v1/customers/', {'gender': 'male'})
        self.assertEqual(male.status_code, status.HTTP_200_OK)
        self.assertEqual(male.data['count'], 2)

        age30 = self.client.get(
            '/api/v1/customers/',
            {'age_min': 30, 'age_max': 30},
        )
        self.assertEqual(age30.status_code, status.HTTP_200_OK)
        self.assertEqual(age30.data['count'], 2)

        combined = self.client.get(
            '/api/v1/customers/',
            {'gender': 'female', 'age_min': 25, 'age_max': 25},
        )
        self.assertEqual(combined.status_code, status.HTTP_200_OK)
        self.assertEqual(combined.data['count'], 1)
        self.assertEqual(combined.data['results'][0]['full_name'], 'Nina')

        bad_gender = self.client.get('/api/v1/customers/', {'gender': 'unknown'})
        self.assertEqual(bad_gender.status_code, status.HTTP_400_BAD_REQUEST)

        open_ended = self.client.get('/api/v1/customers/', {'age_min': 31})
        self.assertEqual(open_ended.status_code, status.HTTP_200_OK)
        self.assertEqual(open_ended.data['count'], 1)
        self.assertEqual(open_ended.data['results'][0]['full_name'], 'Reza')

        bad_age_min = self.client.get('/api/v1/customers/', {'age_min': 'abc'})
        self.assertEqual(bad_age_min.status_code, status.HTTP_400_BAD_REQUEST)

        bad_range = self.client.get(
            '/api/v1/customers/',
            {'age_min': 30, 'age_max': 20},
        )
        self.assertEqual(bad_range.status_code, status.HTTP_400_BAD_REQUEST)

    def test_total_items_purchased_counts_only_completed_sale_quantities(self):
        customer = create_customer(
            self.store,
            full_name='Buyer',
            phone_number='09333333333',
            gender='male',
            age=35,
        )
        product = create_product(self.store)
        variant = create_variant(product, current_stock=10)
        # Re-fetch the seller membership from the store created in setUp.
        seller = StoreMembership.objects.get(store=self.store)

        # Two completed sales: quantities 2 and 3 -> total 5.
        for qty in (2, 3):
            sale = create_sale(
                self.store,
                seller,
                customer=customer,
                status=Sale.StatusChoices.COMPLETED,
            )
            create_sale_item(sale, variant, quantity=qty)

        # A draft sale must NOT count toward the total.
        draft = create_sale(
            self.store,
            seller,
            customer=customer,
            status=Sale.StatusChoices.DRAFT,
        )
        create_sale_item(draft, variant, quantity=100)

        response = self.client.get('/api/v1/customers/', {'search': 'Buyer'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(
            response.data['results'][0]['total_items_purchased'],
            5,
        )


class WantedApiTests(TestCase):
    def setUp(self):
        self.media_directory = TemporaryDirectory()
        self.addCleanup(self.media_directory.cleanup)
        self.media_settings = override_settings(
            MEDIA_ROOT=self.media_directory.name,
        )
        self.media_settings.enable()
        self.addCleanup(self.media_settings.disable)

        self.user = create_user()
        self.store, _ = create_store(self.user)
        self.client = authenticated_client(self.user)
        self.product = create_product(self.store)
        self.customer = create_customer(self.store)

    def test_create_wanted_preserves_request_data_and_increments_count(self):
        payload = {
            'product': self.product.id,
            'product_name': 'Rare Shoe',
            'brand': 'Brand X',
            'size': '42',
            'customer': self.customer.id,
        }

        first_response = self.client.post(
            '/api/v1/wanted/',
            payload,
            format='json',
        )
        second_response = self.client.post(
            '/api/v1/wanted/',
            payload,
            format='json',
        )

        self.assertEqual(first_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second_response.status_code, status.HTTP_201_CREATED)
        wanted = WantedProduct.objects.get(
            store=self.store,
            product_name='Rare Shoe',
            size='42',
        )
        self.assertEqual(wanted.brand, 'Brand X')
        self.assertEqual(wanted.wanted_count, 2)
        requests = WantedCustomerRequest.objects.filter(wanted_product=wanted)
        self.assertEqual(requests.count(), 2)
        self.assertTrue(requests.filter(customer=self.customer).exists())
        self.assertTrue(requests.filter(created_by=self.user).exists())

    def test_wanted_request_image_is_returned_in_customer_history(self):
        response = self.client.post(
            '/api/v1/wanted/',
            {
                'product_name': 'Rare Shoe',
                'brand': 'Brand X',
                'size': '42',
                'customer': self.customer.id,
                'image': create_uploaded_image('reference.png'),
            },
            format='multipart',
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertIn(
            '/media/wanted-requests/',
            response.data['cover_image'],
        )

        wanted = WantedProduct.objects.get(
            store=self.store,
            product_name='Rare Shoe',
            size='42',
        )
        customer_request = wanted.customer_requests.get()
        self.assertTrue(
            customer_request.image.name.startswith('wanted-requests/')
        )
        self.assertTrue(
            customer_request.image.storage.exists(customer_request.image.name)
        )

        history_response = self.client.get(
            f'/api/v1/wanted/{wanted.id}/requests/'
        )

        self.assertEqual(history_response.status_code, status.HTTP_200_OK)
        self.assertIn(
            '/media/wanted-requests/',
            history_response.data['results'][0]['image'],
        )

        list_response = self.client.get('/api/v1/wanted/')
        self.assertEqual(list_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            list_response.data['results'][0]['cover_image'],
            response.data['cover_image'],
        )

    def test_wanted_cover_uses_latest_request_with_an_image(self):
        wanted = create_wanted_product(self.store)
        first_request = WantedCustomerRequest.objects.create(
            wanted_product=wanted,
            customer=self.customer,
            created_by=self.user,
            image=create_uploaded_image('first.png'),
        )
        second_request = WantedCustomerRequest.objects.create(
            wanted_product=wanted,
            customer=self.customer,
            created_by=self.user,
            image=create_uploaded_image('second.png'),
        )
        same_created_at = timezone.now()
        WantedCustomerRequest.objects.filter(
            id__in=[first_request.id, second_request.id]
        ).update(created_at=same_created_at)

        response = self.client.get('/api/v1/wanted/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertTrue(
            response.data['results'][0]['cover_image'].endswith(
                second_request.image.url
            )
        )

    def test_wanted_cover_skips_newer_request_without_an_image(self):
        wanted = create_wanted_product(self.store)
        request_with_image = WantedCustomerRequest.objects.create(
            wanted_product=wanted,
            customer=self.customer,
            created_by=self.user,
            image=create_uploaded_image('reference.png'),
        )
        WantedCustomerRequest.objects.create(
            wanted_product=wanted,
            customer=self.customer,
            created_by=self.user,
            image=None,
        )

        response = self.client.get('/api/v1/wanted/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            response.data['results'][0]['cover_image'].endswith(
                request_with_image.image.url
            )
        )

    def test_wanted_cover_falls_back_to_linked_product_image(self):
        self.product.image = create_uploaded_image('product-cover.png')
        self.product.save(update_fields=['image'])
        wanted = create_wanted_product(
            self.store,
            product=self.product,
        )
        WantedCustomerRequest.objects.create(
            wanted_product=wanted,
            customer=self.customer,
            created_by=self.user,
        )

        response = self.client.get(f'/api/v1/wanted/{wanted.id}/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(
            response.data['cover_image'].endswith(self.product.image.url)
        )

    def test_wanted_cover_is_null_without_request_or_product_image(self):
        wanted = create_wanted_product(self.store)
        WantedCustomerRequest.objects.create(
            wanted_product=wanted,
            customer=self.customer,
            created_by=self.user,
        )

        response = self.client.get(f'/api/v1/wanted/{wanted.id}/')

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsNone(response.data['cover_image'])

    def test_wanted_cover_does_not_expose_other_store_wanted_product(self):
        other_store, _ = create_store()
        other_wanted = create_wanted_product(other_store)
        WantedCustomerRequest.objects.create(
            wanted_product=other_wanted,
            customer=create_customer(other_store),
            image=create_uploaded_image('other-store.png'),
        )

        detail_response = self.client.get(
            f'/api/v1/wanted/{other_wanted.id}/'
        )
        list_response = self.client.get('/api/v1/wanted/')

        self.assertEqual(
            detail_response.status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertNotIn(
            other_wanted.id,
            [item['id'] for item in list_response.data['results']],
        )

    def test_wanted_list_cover_query_count_is_constant(self):
        create_wanted_product(self.store)

        with CaptureQueriesContext(connection) as one_wanted_queries:
            one_response = self.client.get('/api/v1/wanted/')

        for index in range(8):
            wanted = create_wanted_product(
                self.store,
                product=self.product if index % 2 else None,
            )
            WantedCustomerRequest.objects.create(
                wanted_product=wanted,
                customer=self.customer,
                created_by=self.user,
                image=(
                    create_uploaded_image(f'reference-{index}.png')
                    if index % 2
                    else None
                ),
            )

        with CaptureQueriesContext(connection) as many_wanted_queries:
            many_response = self.client.get('/api/v1/wanted/')

        self.assertEqual(one_response.status_code, status.HTTP_200_OK)
        self.assertEqual(many_response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            len(many_wanted_queries),
            len(one_wanted_queries),
        )

    def test_each_customer_request_keeps_its_own_image(self):
        payload = {
            'product_name': 'Rare Shoe',
            'brand': 'Brand X',
            'size': '42',
            'customer': self.customer.id,
        }

        first_response = self.client.post(
            '/api/v1/wanted/',
            {**payload, 'image': create_uploaded_image('first.png')},
            format='multipart',
        )
        second_response = self.client.post(
            '/api/v1/wanted/',
            {**payload, 'image': create_uploaded_image('second.png')},
            format='multipart',
        )

        self.assertEqual(first_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second_response.status_code, status.HTTP_201_CREATED)

        wanted = WantedProduct.objects.get(
            store=self.store,
            product_name='Rare Shoe',
            size='42',
        )
        image_names = list(
            wanted.customer_requests.order_by('id').values_list(
                'image',
                flat=True,
            )
        )

        self.assertEqual(wanted.wanted_count, 2)
        self.assertEqual(len(image_names), 2)
        self.assertNotEqual(image_names[0], image_names[1])

    def test_wanted_request_rejects_non_image_upload(self):
        response = self.client.post(
            '/api/v1/wanted/',
            {
                'product_name': 'Rare Shoe',
                'size': '42',
                'customer': self.customer.id,
                'image': SimpleUploadedFile(
                    'not-an-image.png',
                    b'not an image',
                    content_type='image/png',
                ),
            },
            format='multipart',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('image', response.data)

    @override_settings(IMAGE_UPLOAD_MAX_SIZE_BYTES=10)
    def test_wanted_request_rejects_image_over_size_limit(self):
        response = self.client.post(
            '/api/v1/wanted/',
            {
                'product_name': 'Rare Shoe',
                'size': '42',
                'customer': self.customer.id,
                'image': create_uploaded_image(),
            },
            format='multipart',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('image', response.data)

    def test_deleting_wanted_product_deletes_request_images_after_commit(self):
        create_response = self.client.post(
            '/api/v1/wanted/',
            {
                'product_name': 'Rare Shoe',
                'size': '42',
                'customer': self.customer.id,
                'image': create_uploaded_image(),
            },
            format='multipart',
        )
        wanted = WantedProduct.objects.get(id=create_response.data['id'])
        customer_request = wanted.customer_requests.get()
        image_name = customer_request.image.name
        storage = customer_request.image.storage

        with self.captureOnCommitCallbacks(execute=True):
            delete_response = self.client.delete(
                f'/api/v1/wanted/{wanted.id}/'
            )

        self.assertEqual(delete_response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(storage.exists(image_name))

    def test_wanted_requires_customer(self):
        response = self.client.post(
            '/api/v1/wanted/',
            {
                'product_name': 'Rare Shoe',
                'size': '42',
            },
            format='json',
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('customer', response.data)

    def test_wanted_request_history_contains_customer_contact(self):
        second_customer = create_customer(
            self.store,
            full_name='Second Customer',
            phone_number='09128889999',
        )
        payload = {
            'product_name': 'Rare Shoe',
            'brand': 'Brand X',
            'size': '42',
        }

        first_response = self.client.post(
            '/api/v1/wanted/',
            {**payload, 'customer': self.customer.id},
            format='json',
        )
        second_response = self.client.post(
            '/api/v1/wanted/',
            {**payload, 'customer': second_customer.id},
            format='json',
        )

        self.assertEqual(first_response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second_response.status_code, status.HTTP_201_CREATED)

        wanted = WantedProduct.objects.get(
            store=self.store,
            product_name='Rare Shoe',
            size='42',
        )
        response = self.client.get(
            f'/api/v1/wanted/{wanted.id}/requests/'
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 2)

        requests_by_customer = {
            item['customer']: item
            for item in response.data['results']
        }
        self.assertEqual(
            requests_by_customer[self.customer.id]['customer_phone_number'],
            self.customer.phone_number,
        )
        self.assertEqual(
            requests_by_customer[second_customer.id]['customer_name'],
            second_customer.full_name,
        )
        self.assertEqual(
            requests_by_customer[self.customer.id]['created_by'],
            self.user.id,
        )

    def test_wanted_request_history_hides_other_store(self):
        other_store, _ = create_store()
        other_wanted = create_wanted_product(other_store)

        response = self.client.get(
            f'/api/v1/wanted/{other_wanted.id}/requests/'
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_wanted_request_history_preserves_legacy_null_customer(self):
        wanted = create_wanted_product(self.store)
        WantedCustomerRequest.objects.create(
            wanted_product=wanted,
            customer=None,
            created_by=self.user,
        )

        response = self.client.get(
            f'/api/v1/wanted/{wanted.id}/requests/'
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        request_data = response.data['results'][0]
        self.assertIsNone(request_data['customer'])
        self.assertIsNone(request_data['customer_name'])
        self.assertIsNone(request_data['customer_phone_number'])

    def test_wanted_rejects_other_store_relations(self):
        other_store, _ = create_store()
        other_product = create_product(other_store)
        other_customer = create_customer(other_store)

        product_response = self.client.post(
            '/api/v1/wanted/',
            {
                'product': other_product.id,
                'product_name': 'Other',
                'size': '40',
                'customer': self.customer.id,
            },
            format='json',
        )
        customer_response = self.client.post(
            '/api/v1/wanted/',
            {
                'product_name': 'Other',
                'size': '41',
                'customer': other_customer.id,
            },
            format='json',
        )

        self.assertEqual(product_response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(customer_response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_wanted_can_be_updated_and_deleted(self):
        wanted = create_wanted_product(
            self.store,
            product_name='Old Name',
            brand='Old Brand',
            size='40',
        )

        update_response = self.client.patch(
            f'/api/v1/wanted/{wanted.id}/',
            {'product_name': 'New Name', 'brand': 'New Brand', 'size': '41'},
            format='json',
        )
        delete_response = self.client.delete(f'/api/v1/wanted/{wanted.id}/')

        self.assertEqual(update_response.status_code, status.HTTP_200_OK)
        self.assertEqual(update_response.data['product_name'], 'New Name')
        self.assertEqual(update_response.data['brand'], 'New Brand')
        self.assertEqual(delete_response.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(WantedProduct.objects.filter(id=wanted.id).exists())

    def test_wanted_search_matches_name_brand_or_size(self):
        matching = create_wanted_product(
            self.store,
            product_name='Air Zoom',
            brand='Nike',
            size='43',
        )
        create_wanted_product(self.store, product_name='Classic Shirt')

        for search in ['zoom', 'nike', '43']:
            with self.subTest(search=search):
                response = self.client.get('/api/v1/wanted/', {'search': search})
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertEqual(response.data['count'], 1)
                self.assertEqual(response.data['results'][0]['id'], matching.id)

    def test_wanted_filters_are_combined_and_validated(self):
        today = timezone.localdate().isoformat()
        matching = create_wanted_product(
            self.store,
            product=self.product,
            product_name='Popular Shoe',
            size='44',
            wanted_count=5,
        )
        create_wanted_product(self.store, wanted_count=1)

        response = self.client.get('/api/v1/wanted/', {
            'min_count': 5,
            'product_id': self.product.id,
            'date_from': today,
            'date_to': today,
        })
        invalid_count = self.client.get('/api/v1/wanted/', {'min_count': 0})
        invalid_range = self.client.get('/api/v1/wanted/', {
            'date_from': '2026-08-22',
            'date_to': '2026-08-21',
        })

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['count'], 1)
        self.assertEqual(response.data['results'][0]['id'], matching.id)
        self.assertEqual(invalid_count.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(invalid_range.status_code, status.HTTP_400_BAD_REQUEST)


class WantedConcurrencyTests(TransactionTestCase):
    reset_sequences = True

    def test_concurrent_requests_do_not_lose_wanted_count(self):
        user = create_user()
        store, _ = create_store(user)
        customer = create_customer(store)
        barrier = Barrier(2)
        outcomes = []

        def record_request(store_id, user_id, customer_id):
            close_old_connections()
            try:
                barrier.wait()
                create_wanted(
                    store=Store.objects.get(pk=store_id),
                    product_name='Concurrent Product',
                    brand='Brand',
                    size='42',
                    customer=Customer.objects.get(pk=customer_id),
                    user=User.objects.get(pk=user_id),
                )
                outcomes.append('created')
            finally:
                close_old_connections()

        threads = [
            Thread(
                target=record_request,
                args=(store.id, user.id, customer.id),
            )
            for _ in range(2)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)

        wanted = WantedProduct.objects.get(
            store=store,
            product_name='Concurrent Product',
            size='42',
        )
        self.assertEqual(outcomes, ['created', 'created'])
        self.assertEqual(wanted.wanted_count, 2)
        self.assertEqual(wanted.customer_requests.count(), 2)
