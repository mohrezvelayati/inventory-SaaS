from django.contrib import admin
from .models import Sale, SaleItem, SalePayment


admin.site.register(Sale)
admin.site.register(SaleItem)
admin.site.register(SalePayment)
