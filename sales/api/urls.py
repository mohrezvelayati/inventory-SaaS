from django.urls import path

from sales.api.views import (
    SaleCancelView,
    SaleCompleteView,
    SaleCreditRepaymentView,
    SaleDebtSummaryView,
    SaleDebtorListView,
    SaleCreateView,
    SaleDetailView,
    SaleItemCreateView,
    SaleItemDetailView,
    SaleListView,
)

urlpatterns = [

    path("",SaleListView.as_view()),
    path("create/",SaleCreateView.as_view()),
    path("debtors/", SaleDebtorListView.as_view(), name="sale-debtor-list"),
    path("debtors/summary/", SaleDebtSummaryView.as_view(), name="sale-debt-summary"),
    path("<int:sale_id>/", SaleDetailView.as_view()),
    path("<int:sale_id>/items/",SaleItemCreateView.as_view()),
    path('<int:sale_id>/items/<int:item_id>/',SaleItemDetailView.as_view()),
    path("<int:sale_id>/complete/",SaleCompleteView.as_view()),
    path("<int:sale_id>/credit-repayments/", SaleCreditRepaymentView.as_view()),
    path("<int:sale_id>/cancel/",SaleCancelView.as_view()),

]
