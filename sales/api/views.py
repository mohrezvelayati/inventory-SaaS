from decimal import Decimal

from rest_framework.generics import CreateAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework import generics, status
from rest_framework.views import APIView
from rest_framework.response import Response
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.db.models import Count, F, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce
from datetime import datetime
from rest_framework.exceptions import ValidationError
from drf_spectacular.utils import OpenApiParameter, extend_schema


from sales.api.serializers import (
    SaleCreateSerializer,
    SaleCompleteSerializer,
    SaleCreditRepaymentSerializer,
    SaleDebtorSerializer,
    SaleItemCreateSerializer,
    SaleItemUpdateSerializer,
    SaleSerializer,
)
from sales.services import (
    add_sale_item,
    cancel_sale,
    complete_sale,
    create_sale,
    delete_draft_sale,
    delete_sale_item,
    record_credit_repayment,
    update_sale_item,
)
from sales.models import Sale, SaleCreditRepayment, SaleItem
from stores.services import get_current_membership, MembershipResolutionError
from sales.permissions import CanCreateSale, CanViewSales



class SaleCreateView(CreateAPIView):

    serializer_class = SaleCreateSerializer
    permission_classes = [IsAuthenticated, CanCreateSale]


    def perform_create(self, serializer):
        try:
            membership = get_current_membership(self.request.user)
        except MembershipResolutionError as error:
            raise Http404('Store Not Found') from error

        sale = create_sale(
            store=membership.store,
            seller=membership,
            customer=serializer.validated_data.get('customer'),
            channel=serializer.validated_data['channel'],
            payment_method=serializer.validated_data['payment_method'],
        )

        serializer.instance = sale




class SaleItemCreateView(generics.CreateAPIView):

    serializer_class = SaleItemCreateSerializer

    permission_classes = [IsAuthenticated, CanCreateSale]


    def perform_create(self, serializer):

        try:
            membership = get_current_membership(self.request.user)
        except MembershipResolutionError:
            raise Http404("Sale not found.")

        sale = get_object_or_404(
            Sale.objects.select_related("store"),
            id=self.kwargs["sale_id"],
            store=membership.store,
        )


        sale_item = add_sale_item(
            sale=sale,
            variant=serializer.validated_data["variant"],
            quantity=serializer.validated_data["quantity"],
            discount=serializer.validated_data.get("discount",0)
        )
        serializer.instance = sale_item



class SaleItemDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = SaleItemUpdateSerializer
    permission_classes = [IsAuthenticated, CanCreateSale]
    lookup_url_kwarg = 'item_id'

    http_method_names = [
        'patch',
        'delete',
        'head',
        'options',
    ]

    def get_queryset(self):
        try:
            membership = get_current_membership(self.request.user)
        except MembershipResolutionError as error:
            raise Http404('Sale item not found.') from error

        return (
            SaleItem.objects
            .filter(
                sale_id=self.kwargs['sale_id'],
                sale__store_id=membership.store_id,
            )
            .select_related(
                'sale',
                'variant__product',
            )
        )

    def perform_update(self, serializer):
        updated_sale_item = update_sale_item(
            sale_item=serializer.instance,
            quantity=serializer.validated_data.get('quantity'),
            discount=serializer.validated_data.get('discount'),
        )

        serializer.instance = updated_sale_item

    def perform_destroy(self, instance):
        delete_sale_item(sale_item=instance)


@extend_schema(
    tags=["sales"],
    description="تکمیل یک فاکتور (تغییر وضعیت به completed)",
    methods=["POST"],
    request=SaleCompleteSerializer,
    responses={
        200: {
            "type": "object",
            "properties": {"message": {"type": "string"}},
        }
    },
)
class SaleCompleteView(APIView):

    permission_classes = [IsAuthenticated, CanCreateSale]


    def post(self, request, sale_id):
        try:
            membership = get_current_membership(request.user)
        except MembershipResolutionError:
            raise Http404("Sale not found.")

        sale = get_object_or_404(
            Sale.objects.select_related("store"),
            id=sale_id,
            store=membership.store,
        )

        serializer = SaleCompleteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        complete_sale(
            sale=sale,
            user=request.user,
            payments=serializer.validated_data.get('payments'),
            digipay_markup_percent=serializer.validated_data[
                'digipay_markup_percent'
            ],
            credit_amount=serializer.validated_data['credit_amount'],
        )

        return Response(
            {"message": "Sale completed successfully"},
            status=status.HTTP_200_OK
        )
    

class SaleDetailView(generics.RetrieveDestroyAPIView):
    serializer_class = SaleSerializer
    permission_classes = [IsAuthenticated, CanViewSales]
    lookup_url_kwarg = 'sale_id'

    def get_permissions(self):
        permission_classes = self.permission_classes

        if self.request.method == 'DELETE':
            permission_classes = [IsAuthenticated, CanCreateSale]

        return [
            permission()
            for permission in permission_classes
        ]

    def get_queryset(self):
        try:
            membership = get_current_membership(self.request.user)
        except MembershipResolutionError as error:
            raise Http404('Store Not Found') from error

        return (
            Sale.objects
            .filter(store=membership.store)
            .annotate(repaid_amount=Sum('credit_repayments__amount', default=0))
            .select_related('customer')
            .prefetch_related(
                'items__variant__product',
                'payments',
            )
        )

    def perform_destroy(self, instance):
        delete_draft_sale(sale=instance)


@extend_schema(parameters=[
    OpenApiParameter('outstanding', bool, description='Filter sales by whether they have open credit.'),
    OpenApiParameter('customer_id', int, description='Filter by the current-store customer ID.'),
])
class SaleListView(generics.ListAPIView):
    serializer_class = SaleSerializer
    permission_classes = [IsAuthenticated, CanViewSales]

    def get_queryset(self):
        try:
            membership = get_current_membership(self.request.user)
        except MembershipResolutionError as error:
            raise Http404("Store Not Found") from error

        sales = Sale.objects.filter(store=membership.store).annotate(
            repaid_amount=Sum('credit_repayments__amount', default=0),
        )

        customer_id = self.request.query_params.get("customer_id")
        if customer_id is not None:
            try:
                customer_id = int(customer_id)
            except ValueError as error:
                raise ValidationError({"customer_id": "Use a positive integer."}) from error
            if not 0 < customer_id <= 2**63 - 1:
                raise ValidationError({"customer_id": "Use a valid positive integer."})
            sales = sales.filter(customer_id=customer_id)

        outstanding = self.request.query_params.get("outstanding")
        if outstanding is not None:
            open_credit = Q(status=Sale.StatusChoices.COMPLETED, credit_amount__gt=F('repaid_amount'))
            if outstanding == "true":
                sales = sales.filter(open_credit)
            elif outstanding == "false":
                sales = sales.exclude(open_credit)
            else:
                raise ValidationError({"outstanding": "Use true or false."})

        status_filter = self.request.query_params.get("status")
        channel_filter = self.request.query_params.get("channel")
        date_from_value = self.request.query_params.get("date_from")
        date_to_value = self.request.query_params.get("date_to")
        search = self.request.query_params.get("search", "").strip()

        if search:
            query = (
                Q(customer__full_name__icontains=search) |
                Q(customer__phone_number__icontains=search)
            )
            if search.isdigit():
                query |= Q(sale_number=int(search))
            sales = sales.filter(query)

        if status_filter:
            if status_filter not in Sale.StatusChoices.values:
                raise ValidationError({"status": "Invalid sale status."})

            sales = sales.filter(status=status_filter)

        if channel_filter:
            if channel_filter not in Sale.ChannelChoices.values:
                raise ValidationError({"channel": "Invalid sale channel."})

            sales = sales.filter(channel=channel_filter)

        date_from = self.parse_date_parameter(
            name="date_from",
            value=date_from_value,
        )
        date_to = self.parse_date_parameter(
            name="date_to",
            value=date_to_value,
        )

        if date_from and date_to and date_from > date_to:
            raise ValidationError({"date_to": "date_to must be on or after date_from."})

        if date_from:
            sales = sales.filter(created_at__date__gte=date_from)

        if date_to:
            sales = sales.filter(created_at__date__lte=date_to)

        return (
            sales
            .select_related("customer")
            .prefetch_related(
                "items__variant__product",
                "payments",
            )
            .order_by("-created_at", "-id")
        )

    @staticmethod
    def parse_date_parameter(name, value):
        if not value:
            return None

        try:
            return datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError as error:
            raise ValidationError({
                name: "Date must use YYYY-MM-DD format."
            }) from error


class SaleDebtorListView(generics.ListAPIView):
    serializer_class = SaleDebtorSerializer
    permission_classes = [IsAuthenticated, CanViewSales]

    def get_queryset(self):
        try:
            membership = get_current_membership(self.request.user)
        except MembershipResolutionError as error:
            raise Http404("Store not found.") from error

        # Sum receipts per invoice first so multiple receipts never multiply its credit.
        repayments = (
            SaleCreditRepayment.objects.filter(sale_id=OuterRef('pk'))
            .values('sale_id')
            .annotate(total=Sum('amount'))
            .values('total')
        )
        return (
            Sale.objects.filter(
                store_id=membership.store_id,
                customer__store_id=membership.store_id,
                status=Sale.StatusChoices.COMPLETED,
                credit_amount__gt=0,
            )
            .alias(balance=F('credit_amount') - Coalesce(Subquery(repayments), Decimal('0')))
            .filter(balance__gt=0)
            .values('customer_id', customer_name=F('customer__full_name'))
            .annotate(outstanding_amount=Sum('balance'), open_invoice_count=Count('pk'))
            .order_by('-outstanding_amount', 'customer_id')
        )


class SaleCreditRepaymentView(generics.ListCreateAPIView):
    serializer_class = SaleCreditRepaymentSerializer
    permission_classes = [IsAuthenticated, CanViewSales]

    def get_permissions(self):
        if self.request.method == 'POST':
            return [IsAuthenticated(), CanCreateSale()]
        return super().get_permissions()

    def get_sale(self):
        try:
            membership = get_current_membership(self.request.user)
        except MembershipResolutionError as error:
            raise Http404("Sale not found.") from error
        return get_object_or_404(Sale, pk=self.kwargs['sale_id'], store_id=membership.store_id)

    def get_queryset(self):
        return self.get_sale().credit_repayments.order_by('-created_at', '-id')

    @extend_schema(responses={200: SaleCreditRepaymentSerializer, 201: SaleCreditRepaymentSerializer})
    def create(self, request, *args, **kwargs):
        sale = self.get_sale()
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        repayment, created = record_credit_repayment(
            sale=sale,
            user=request.user,
            **serializer.validated_data,
        )
        return Response(
            self.get_serializer(repayment).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


@extend_schema(
    tags=["sales"],
    description="لغو یک فاکتور (تغییر وضعیت به cancelled)",
    methods=["POST"],
    request=None,
    responses={
        200: {
            "type": "object",
            "properties": {"message": {"type": "string"}},
        }
    },
)
class SaleCancelView(APIView):
    permission_classes = [IsAuthenticated, CanCreateSale]

    def post(self, request, sale_id):
        try:
            membership = get_current_membership(request.user)
        except MembershipResolutionError:
            raise Http404("Sale not found.")

        sale = get_object_or_404(
            Sale.objects.select_related("store"),
            id=sale_id,
            store=membership.store,
        )

        cancel_sale(sale=sale, user=request.user)

        return Response(
            {"message": "Sale canceled successfully"},
            status=status.HTTP_200_OK
        )
