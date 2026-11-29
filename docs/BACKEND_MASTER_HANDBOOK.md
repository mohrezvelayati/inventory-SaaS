# کتاب جامع و عمیق Backend پروژه Inventory SaaS

> مخاطب: Backend Developer مبتدی تا Junior  
> مبنای بررسی: Source Code موجود در Repository در تاریخ 2026-08-31  
> قاعدهٔ خواندن: هرجا عبارت **Unverified / Needs Confirmation** آمده، کد به‌تنهایی برای تأیید وضعیت بیرونی (مثلاً تنظیم Cloud) کافی نبوده است. بخش‌های «Concern» یا «Suggested improvement» توصیف Feature موجود نیستند؛ تحلیل و پیشنهادند.

---

## فهرست مطالب

1. [Project Overview و Mental Model](#1-project-overview-و-mental-model)
2. [Technology Stack](#2-technology-stack)
3. [Repository Map](#3-repository-map)
4. [Django Project Architecture](#4-django-project-architecture)
5. [Application Startup](#5-application-startup)
6. [Django و DRF Request Lifecycle](#6-django-و-drf-request-lifecycle)
7. [URL Routing و Route Map](#7-url-routing-و-route-map)
8. [Views و ViewSets](#8-views-و-viewsets)
9. [Serializers Deep Dive](#9-serializers-deep-dive)
10. [Models Deep Dive](#10-models-deep-dive)
11. [PostgreSQL و ERD](#11-postgresql-و-erd)
12. [Django ORM Deep Dive](#12-django-orm-deep-dive)
13. [Migrations](#13-migrations)
14. [JWT Authentication Deep Dive](#14-jwt-authentication-deep-dive)
15. [User Model و Password Security](#15-user-model-و-password-security)
16. [Authentication در برابر Authorization](#16-authentication-در-برابر-authorization)
17. [Middleware](#17-middleware)
18. [Validation](#18-validation)
19. [Business Logic](#19-business-logic)
20. [Transactions و Concurrency](#20-transactions-و-concurrency)
21. [Error Handling](#21-error-handling)
22. [HTTP Status Codes](#22-http-status-codes)
23. [Feature-by-Feature Deep Trace](#23-feature-by-feature-deep-trace)
24. [Database Performance Review](#24-database-performance-review)
25. [Security Review](#25-security-review)
26. [Code Quality و Architecture Review](#26-code-quality-و-architecture-review)
27. [Django Anti-Patterns](#27-django-anti-patterns)
28. [Debugging Handbook](#28-debugging-handbook)
29. [Django Shell Exercises](#29-django-shell-exercises)
30. [Frontend برای Backend Developer](#30-frontend-برای-backend-developer)
31. [Backend Concepts Learned From This Project](#31-backend-concepts-learned-from-this-project)
32. [Glossary](#32-glossary)
33. [Learning Roadmap](#33-learning-roadmap)
34. [Check Your Understanding و Answer Key](#34-check-your-understanding-و-answer-key)
35. [Practical Exercises](#35-practical-exercises)
36. [Final Mental Model](#36-final-mental-model)

---

## 1. Project Overview و Mental Model

### پروژه چه مسئله‌ای حل می‌کند؟

Inventory SaaS یک API چندمستاجری (multi-tenant) برای فروشگاه‌های کوچک است. هر کاربر MVP حداکثر عضو یک فروشگاه است. سیستم محصول و سایز، موجودی، مشتری، فروش، کالای درخواستی، داشبورد، گزارش، کارمند و دعوت‌نامه را مدیریت می‌کند. «چندمستاجری» اینجا یعنی دادهٔ Store A حتی با دانستن ID نباید برای کاربر Store B قابل مشاهده یا تغییر باشد.

کاربران اصلی:

- `manager`: مالک/مدیر؛ مدیریت اعضا و تنظیمات و دسترسی ضمنی به همهٔ capabilityها.
- `seller`: فروشنده با دسترسی‌های پیش‌فرض فروش، مشاهدهٔ موجودی و داشبورد.
- `admin`: کارمند عملیاتی گسترده‌تر؛ در MVP مدیر اعضا نیست.

Backend مرجع امنیت، اعتبارسنجی، قواعد موجودی و فروش، Transaction، ذخیره‌سازی و گزارش است. Frontend یک React client فارسی/RTL است که فرم، Navigation، caching و UX را می‌سازد؛ PermissionGate آن امنیت واقعی نیست.

### Mental Model اولیه

```mermaid
flowchart LR
    UI["React UI"] --> CLIENT["apiRequest + feature API"]
    CLIENT --> URL["Django URL resolver"]
    URL --> DRF["DRF authentication + permissions"]
    DRF --> VIEW["API View / Generic View"]
    VIEW --> SER["Serializer validation"]
    SER --> SVC["Service business rules"]
    SVC --> ORM["Django ORM"]
    ORM --> PG[("PostgreSQL")]
    PG --> ORM --> SER --> CLIENT --> UI
```

مهم‌ترین اصل ذهنی: `ProductVariant.current_stock` فقط یک عدد ساده نیست؛ cache موجودی است و `InventoryMovement` دفتر حسابرسی آن. تغییر موجودی باید از `inventory.services.create_inventory_movement()` عبور کند. دومین اصل: هر Lookup تجاری باید با Store فعلی scope شود.

### سؤالات سنجش فصل

1. چرا مخفی کردن دکمه در Frontend جای Permission backend را نمی‌گیرد؟
2. اگر Variant متعلق به Store دیگری باشد، دانستن ID آن چرا نباید کافی باشد؟
3. چرا `current_stock` و movement audit هر دو لازم‌اند؟

---

## 2. Technology Stack

| جزء | نسخه/پیاده‌سازی واقعی | چرا و کجا |
|---|---|---|
| Python | 3.12؛ Docker image دقیقاً `3.12.13-slim` | runtime زبان؛ `Dockerfile` و CI |
| Django | 5.2.17 | project/app، ORM، migrations، middleware، auth |
| DRF | 3.16.1 | APIView، generics، Serializer، Permission، pagination |
| PostgreSQL | Compose/CI: `postgres:17-alpine` | DB رابطه‌ای، constraint و row lock |
| SimpleJWT | 5.5.1 | access/refresh، rotation، blacklist |
| drf-spectacular | 0.30.0 | OpenAPI و Swagger در `/schema/` و `/docs/` |
| psycopg | 3.2.13 binary | PostgreSQL driver |
| django-cors-headers | 4.9.0 | CORS middleware و allow-list |
| dj-database-url | 3.1.2 | تبدیل `DATABASE_URL` به `DATABASES` |
| Gunicorn | 26.1.0 | Production WSGI server |
| WhiteNoise | 6.12.0 | static files در Production |
| Sentry SDK | 2.68.1 | monitoring اختیاری با `SENTRY_DSN` |
| python-json-logger | 4.2.0 | log ساخت‌یافتهٔ Production |
| Ruff | 0.16.4 (dev) | lint محدود به خطاهای منتخب |

Package manager عملاً `pip` با فایل‌های pin شدهٔ `requirements.txt` و `requirements-dev.txt` است؛ Poetry/Pipenv وجود ندارد. PostgreSQL default URL در `config/settings/base.py` است. در Production، Render مقدار واقعی را inject می‌کند.

اجزای Runtime: `docker/entrypoint.sh` در صورت `RUN_MIGRATIONS=true` migration اجرا می‌کند؛ `docker/start.sh` Gunicorn را با 2 worker پیش‌فرض و 2 thread اجرا می‌کند. Render در فرانکفورت و health check روی readiness تنظیم شده است. SMS recovery از backendهای `fake`، `disabled` یا `kavenegar` پشتیبانی می‌کند. تنظیم واقعی Kavenegar و backup بیرون Repository است: **Unverified / Needs Confirmation**.

---

## 3. Repository Map

```text
inventory-SaaS/
├── manage.py                     CLI؛ development settings پیش‌فرض
├── config/                       settings, root URLs, WSGI/ASGI, health, middleware
├── users/                        User، JWT-facing views، password reset/SMS
├── stores/                       Store، membership، capabilities، invitations
├── catalog/                      Category، Product، ProductVariant
├── inventory/                    movement ledger و stock mutation
├── sales/                        draft، items، checkout، cancellation
├── customers/                    tenant-scoped customer CRUD
├── wanted/                       demand aggregation و request audit
├── dashboard/                    query services و reports؛ model تجاری ندارد
├── tests/                        integration، tenant، concurrency، schema، smoke
├── docs/                         deployment/operations/demo و همین کتاب
├── docker/ + Dockerfile          image startup
├── compose.yaml                  local PostgreSQL + Django
├── render.yaml                   deployment declaration
├── requirements*.txt             dependencies
├── pyproject.toml                Ruff config
├── README.md                     overview کوتاه
└── AI_PROJECT_HANDOFF.md         تصمیم‌ها و handoff؛ کد اولویت بالاتر دارد
```

در هر app، `models.py` را برای schema، `api/serializers.py` برای contract، `api/views.py` برای HTTP، `api/urls.py` برای route، `services.py` برای mutation و `permissions.py` برای authorization بخوان. `admin.py` فقط registration در Django Admin است و API behavior را تعریف نمی‌کند. فایل‌های `tests.py` داخل appها فقط import از suite مرکزی هستند.

نکتهٔ Repository: داخل `wanted/migrations/` سه backup file با نام دارای فاصله و `.DS_Store` روی دیسک وجود دارد ولی Git آن‌ها را ignore می‌کند. Migration معتبر tracked همان `0001_initial.py` و `0002_...py` است. حذف این artifacts در scope این Documentation نبود.

---

## 4. Django Project Architecture

### Project در برابر App

Project ظرف کل سایت و configuration است (`config`). App یک domain نسبتاً مستقل مثل `sales` است. App بدون ثبت در `INSTALLED_APPS` model discovery و migration ندارد. هر app این پروژه یک لایهٔ domain است، نه microservice؛ همه در یک process و یک DB اجرا می‌شوند.

| App | مسئولیت | Modelهای کلیدی | وابستگی‌های مهم |
|---|---|---|---|
| users | هویت و recovery | `User`, `PasswordResetChallenge` | stores، SimpleJWT blacklist، SMS |
| stores | tenancy و authorization | `Store`, `StoreMembership`, `Permission`, `MembershipPermission`, `StoreInvitation` | users؛ sales در data migration |
| catalog | catalog و قیمت | `Category`, `Product`, `ProductVariant` | stores |
| inventory | stock ledger | `InventoryMovement` | catalog، users |
| customers | مشتری | `Customer` | stores؛ sales annotation |
| sales | state machine فروش | `Sale`, `SaleItem` | stores، customers، catalog، inventory service |
| wanted | تقاضای موجودنشده | `WantedProduct`, `WantedCustomerRequest` | stores، catalog، customers، users |
| dashboard | read model/report query | model ندارد | sales، catalog، wanted |

```mermaid
flowchart TB
    CONFIG["config"] --> USERS["users"]
    CONFIG --> STORES["stores"]
    CONFIG --> CATALOG["catalog"]
    CONFIG --> INVENTORY["inventory"]
    CONFIG --> SALES["sales"]
    CONFIG --> CUSTOMERS["customers"]
    CONFIG --> WANTED["wanted"]
    CONFIG --> DASH["dashboard"]
    STORES --> USERS
    CATALOG --> STORES
    INVENTORY --> CATALOG
    SALES --> STORES
    SALES --> CATALOG
    SALES --> CUSTOMERS
    SALES --> INVENTORY
    WANTED --> CATALOG
    WANTED --> CUSTOMERS
    DASH --> SALES
    DASH --> CATALOG
    DASH --> WANTED
```

Pattern غالب write path: View → Serializer → Service → ORM. این pattern صددرصد یکسان نیست: Customer CRUD و Wanted update با generic serializer `.save()` انجام می‌شوند؛ reportها مستقیم query service هستند.

---

## 5. Application Startup

### Development

1. `python manage.py runserver` تابع `main()` را اجرا می‌کند.
2. `DJANGO_SETTINGS_MODULE` در `manage.py` در صورت نبود مقدار روی `config.settings.development` قرار می‌گیرد.
3. development از `base.py` import می‌کند و `DEBUG=True`، hostهای local و CORS local را می‌گذارد.
4. Django `INSTALLED_APPS` را populate می‌کند، modelها و AppConfigهای پیش‌فرض را load می‌کند.
5. middlewareها ساخته می‌شوند و `ROOT_URLCONF=config.urls` route tree را آماده می‌کند.
6. development server درخواست را به WSGI/ASGI application داخلی تحویل می‌دهد.

### Production

`Dockerfile` متغیر `DJANGO_SETTINGS_MODULE=config.settings.production` دارد. `entrypoint.sh` ابتدا migrate و سپس `start.sh`، Gunicorn و `config.wsgi:application` را اجرا می‌کند. `config/wsgi.py` نیز production را default می‌گذارد. ASGI application وجود دارد ولی Render/Gunicorn فعلی از WSGI استفاده می‌کند؛ WebSocket یا async consumer در پروژه نیست.

`production.py` secret/hosts را اجباری، HTTPS redirect/HSTS/cookies را secure، WhiteNoise و JSON logs را فعال می‌کند. Sentry فقط اگر DSN وجود داشته باشد initialize می‌شود و sensitive keys را scrub می‌کند.

### اگر startup شکست خورد

- `ImproperlyConfigured: SECRET_KEY...`: env Production ناقص است.
- DB connection error در migrate: `DATABASE_URL`، network و PostgreSQL را بررسی کن.
- `DisallowedHost`: `ALLOWED_HOSTS`.
- static error: مرحلهٔ `collectstatic` و storage manifest.
- migration graph error: filename/dependencyهای migration.

---

## 6. Django و DRF Request Lifecycle

### Lifecycle عمومی

HTTP request → middleware request path → URL resolver → view setup → DRF `dispatch()` → authentication → permissions → throttling → handler (`get/post/...`) → serializer/query/service → Response → renderer JSON → middleware response path.

Authentication می‌گوید «چه کسی؟»، permission می‌گوید «اجازه دارد؟»، serializer می‌گوید «داده معتبر است؟»، service می‌گوید «state transition مجاز و atomic است؟».

### Trace 1: Login

`POST /api/v1/auth/login/` → `config/urls.py` → `users.api.views.LoginView` → SimpleJWT `TokenObtainPairView` و serializer پیش‌فرض → `authenticate(username,password)` → `User` lookup و password hasher → تولید access/refresh/outstanding token → 200 JSON. `ScopedRateThrottle(auth_login)` قبل از handler اجرا می‌شود.

### Trace 2: ایجاد Product

Frontend `productApi.createProduct()` → `/catalog/products/` → `catalog.api.urls` → `ProductListCreateView` → JWT → `IsAuthenticated` → `CanManageCatalog` → `ProductSerializer` که category queryset را به Store محدود کرده → `perform_create()` → `create_product()` → INSERT product + M2M set → serialization با variants/category prefetch در listها → 201.

### Trace 3: batch purchase

`createBatchPurchase()` → `/inventory/purchases/batch/` → `BatchInventoryPurchaseView` → سه permission (`IsAuthenticated`, inventory, catalog) → serializer validates unique size/positive quantity → tenant-scoped product 404 lookup → `create_batch_purchase()` atomic → product row lock → variant locks → new variant if needed → برای هر item فراخوانی atomic nested `create_inventory_movement()` → variant lock، stock check، UPDATE stock، INSERT movement → response 201. هر exception کل outer transaction را rollback می‌کند.

### Trace 4: checkout

`completeSale()` → `SaleCompleteView.post()` → JWT/`CanCreateSale` → tenant-scoped Sale lookup → `complete_sale()` → lock Sale → ensure draft/non-empty → aggregate quantity per variant → lock variants با order ID → stock validation → negative `sale` movements → status completed → 200. Concurrent checkout روی آخرین واحد در tests تضمین می‌کند فقط یکی موفق شود.

### Trace 5: dashboard

`getDashboard()` → `DashboardView.get()` → membership → `DashboardQuerySerializer` → query services: aggregate sales، inventory، low stock، top products، wanted → PostgreSQL SELECT/aggregate → DRF Response → 200.

### سؤالات سنجش فصل

4. چرا هم Serializer variant را scope می‌کند و هم inventory service دوباره Store را چک می‌کند؟
5. در checkout کدام lock جلوی complete دوبارهٔ یک Sale را می‌گیرد؟
6. اگر Permission قبل از handler رد شود، Serializer اجرا می‌شود؟

---

## 7. URL Routing و Route Map

هیچ DRF Router یا ViewSet registration در پروژه نیست؛ همهٔ routeها با `path()` و `include()` دستی‌اند. بنابراین URLها به‌صورت خودکار از actionها تولید نمی‌شوند.

| Method | URL | View |
|---|---|---|
| GET | `/api/v1/health/live/` | `LiveView` |
| GET | `/api/v1/health/ready/` | `ReadyView` |
| POST | `/api/v1/users/register/` | `RegisterView` |
| GET/PATCH | `/api/v1/users/me/` | `MeView` |
| POST | `/api/v1/auth/login/` | `LoginView` |
| POST | `/api/v1/auth/token/refresh/` | SimpleJWT `TokenRefreshView` |
| POST | `/api/v1/auth/logout/` | `LogoutView` |
| POST | `/api/v1/auth/password/change/` | `PasswordChangeView` |
| POST | `/api/v1/auth/password-reset/request/` | `PasswordResetRequestView` |
| POST | `/api/v1/auth/password-reset/confirm/` | `PasswordResetConfirmView` |
| POST | `/api/v1/stores/` | `StoreCreateView` |
| GET/PATCH | `/api/v1/stores/current/` | `CurrentStoreDetailView` |
| GET/POST | `/api/v1/stores/members/` | `MembershipListCreateView` |
| GET/PATCH/DELETE | `/api/v1/stores/members/{id}/` | `MembershipDetailView` |
| GET | `/api/v1/stores/permissions/` | `PermissionListView` |
| GET/POST | `/api/v1/stores/members/{id}/permissions/` | `MembershipPermissionListCreateView` |
| DELETE | `/api/v1/stores/members/{id}/permissions/{assignment}/` | `MembershipPermissionDetailView` |
| GET/POST | `/api/v1/stores/invitations/` | `StoreInvitationListCreateView` |
| GET | `/api/v1/stores/invitations/preview/{token}/` | `StoreInvitationPreviewView` |
| DELETE | `/api/v1/stores/invitations/{id}/` | `StoreInvitationDestroyView` |
| POST | `/api/v1/stores/invitations/{token}/register/` | `StoreInvitationRegisterView` |
| POST | `/api/v1/stores/invitations/{token}/accept/` | `StoreInvitationAcceptView` |
| GET/POST | `/api/v1/catalog/categories/` | `CategoryListCreateView` |
| GET/PUT/PATCH/DELETE | `/api/v1/catalog/categories/{id}/` | `CategoryDetailView` |
| GET/POST | `/api/v1/catalog/products/` | `ProductListCreateView` |
| GET/PUT/PATCH/DELETE | `/api/v1/catalog/products/{id}/` | `ProductDetailView` |
| PATCH | `/api/v1/catalog/products/{id}/prices/` | `ProductSalePriceUpdateView` |
| GET | `/api/v1/catalog/variants/` | `ProductVariantListView` |
| POST | `/api/v1/catalog/product/{id}/variants/` | `ProductVariantCreateView` |
| GET/PUT/PATCH/DELETE | `/api/v1/catalog/variants/{id}/` | `ProductVariantDetailView` |
| GET | `/api/v1/inventory/` | `InventoryListView` |
| POST | `/api/v1/inventory/movements/create/` | `InventoryMovementCreateView` |
| POST | `/api/v1/inventory/purchases/batch/` | `BatchInventoryPurchaseView` |
| GET | `/api/v1/inventory/movements/history/` | `InventoryMovementHistoryView` |
| GET | `/api/v1/sales/` | `SaleListView` |
| POST | `/api/v1/sales/create/` | `SaleCreateView` |
| GET/DELETE | `/api/v1/sales/{id}/` | `SaleDetailView` |
| POST | `/api/v1/sales/{id}/items/` | `SaleItemCreateView` |
| PATCH/DELETE | `/api/v1/sales/{id}/items/{item}/` | `SaleItemDetailView` |
| POST | `/api/v1/sales/{id}/complete/` | `SaleCompleteView` |
| POST | `/api/v1/sales/{id}/cancel/` | `SaleCancelView` |
| GET/POST | `/api/v1/customers/` | `CustomerListCreateView` |
| GET/PUT/PATCH/DELETE | `/api/v1/customers/{id}/` | `CustomerDetailView` |
| GET/POST | `/api/v1/wanted/` | `WantedListCreateView` |
| GET/PUT/PATCH/DELETE | `/api/v1/wanted/{id}/` | `WantedProductDetailView` |
| GET | `/api/v1/dashboard/` | `DashboardView` |
| GET | `/api/v1/dashboard/reports/` | `ReportView` |
| GET | `/api/v1/schema/`, `/api/v1/docs/` | spectacular |

تمام listهای generic به‌جز invitations از PageNumberPagination سراسری page size=20 استفاده می‌کنند.

---

## 8. Views و ViewSets

پروژه ViewSet، ModelViewSet، function-based API view و `@action` ندارد. Patternها:

- `CreateAPIView`: register، store، sale، item، movement، variant.
- `ListAPIView`/`ListCreateAPIView`: list/filter و create.
- `RetrieveUpdateDestroyAPIView`: CRUD tenant-scoped.
- `GenericAPIView`: endpointهای custom با serializer مثل batch و invite.
- `APIView`: dashboard، health، password، complete/cancel.

`get_queryset()` مهم‌ترین مرز IDOR است؛ مثلاً `ProductDetailView` فقط `Product.objects.filter(store_id=...)` می‌دهد، پس cross-store ID به 404 تبدیل می‌شود. `perform_create/update/destroy()` نقطهٔ اتصال lifecycle generic view به service است. `get_serializer_class()` در `MembershipDetailView` برای PATCH فقط role serializer و برای GET full serializer را انتخاب می‌کند. `get_permissions()` در `SaleDetailView` DELETE را از `view_sales` به `create_sale` تغییر می‌دهد.

نکته: class attribute مثل `queryset=Category.objects.all()` در Category view با `get_queryset()` override شده و request واقعی از scope شده استفاده می‌کند. Register/Me نیز `User.objects.all()` دارند ولی Me `get_object=request.user` است.

Failure path عمومی: unauthenticated→401؛ authenticated بدون capability→403؛ membership/store/object ناموجود→404؛ serializer/service rule→400؛ create→201؛ delete→204.

---

## 9. Serializers Deep Dive

### Flow استاندارد

`request.data` → field parsing → `validate_<field>` → `validate()` → `validated_data` → generic view `perform_create` یا serializer `create/update` → instance → `serializer.data`.

### Serializerهای مهم

- `RegisterSerializer` یک `ModelSerializer<User>` است؛ password `write_only` و در `create()` از `create_user()` استفاده می‌کند. `validate_password()` validators Django را اجرا می‌کند.
- `UserSerializer` membership را با `SerializerMethodField` و `get_current_membership()` می‌سازد. Manager همهٔ codeهای catalog را می‌گیرد؛ employee فقط assignmentهای خودش.
- `StoreSerializer.validate()` ساخت Store دوم را با membership existence رد می‌کند.
- `MembershipSerializer` nested نیست؛ `user` PK input، username/full_name derived read-only، و legacy `invite_username` write-only است.
- `StoreInvitationSerializer.token` فقط response create است؛ raw token field مدل نیست و runtime روی instance attach می‌شود.
- `ProductSerializer.categories` نام API را به model field مفرد `category` map می‌کند؛ queryset در `__init__` tenant-scoped و variants nested read-only است.
- `ProductVariantSerializer.current_stock` read-only است؛ جلوگیری مهم از bypass movement service.
- `InventoryMovementCreateSerializer` فقط purchase/adjustment را Choice می‌کند و variant queryset را scope می‌کند.
- `BatchInventoryPurchaseSerializer` serializer معمولی است چون response/model واحد ندارد؛ itemهای تکراری را رد می‌کند.
- `SaleCreateSerializer` serializer معمولی و customer queryset scoped است. `SaleItemCreateSerializer` variant scoped و price/final read-only است.
- `SaleItemUpdateSerializer` partial business input است؛ اگر هیچ quantity/discount نباشد 400.
- `CustomerSerializer.total_items_purchased` annotation read-only است.
- `WantedSerializer` product/customer PKها را scope و customer را write-only می‌کند.
- Dashboard/report serializers هم query validation و هم output contract را مستند می‌کنند.

### Nested و read/write

`SaleSerializer.items` و `ProductSerializer.variants` nested read-only هستند؛ ایجاد nested خودکار ندارند. `password`, OTP code, refresh و invite inputs write-only‌اند تا response secrets را echo نکند. `unit_cost` عمداً در API SaleItem نمایش داده نشده ولی برای report در DB snapshot می‌شود.

### چه چیز خراب می‌شود؟

اگر request context به serializerهای relation-aware داده نشود، queryset اولیه `none()` می‌ماند و ID معتبر هم invalid می‌شود. Generic views context را خودکار می‌دهند. اگر field read-only نباشد، client ممکن است state محاسباتی مثل stock/status/total را مستقیم تغییر دهد.

---

## 10. Models Deep Dive

همهٔ PKهای ضمنی `BigAutoField` هستند.

### users

- `User(AbstractUser)`: `full_name(255)`, `username(unique)`, `phone_number(11,unique)` و fieldهای ارثی password/is_active/is_staff/groups/... . Custom manager همان Django `UserManager` است.
- `PasswordResetChallenge`: nullable FK user با CASCADE، hashهای phone/IP/code، attempts، indexed expiry/created/hashها، consumed/delivery status. raw OTP ذخیره نمی‌شود.

### stores

- `Store`: name و timestamps.
- `StoreMembership`: FK Store/User با CASCADE، role choices؛ DB unique فقط روی `user` یعنی یک Store برای هر user.
- `Permission`: code globally unique.
- `MembershipPermission`: دو FK با CASCADE و unique(membership,permission).
- `StoreInvitation`: Store/inviter، phone، role seller/admin، unique token hash، status، expiry، nullable accepted_by SET_NULL و timestamps. Check role و partial unique pending `(store,phone)` دارد.

### catalog/inventory

- `Category`: Store FK؛ unique(store,name).
- `Product`: Store FK، nullable/blank description، M2M به Category با join table خودکار.
- `ProductVariant`: Product FK؛ unique(product,size)، Decimal priceها، positive integer stock.
- `InventoryMovement`: Variant FK CASCADE، signed integer quantity، movement choice، creator SET_NULL، note/time. پاک شدن Variant ledger آن را cascade می‌کند.

### customers/sales/wanted

- `Customer`: Store FK، phone و unique(store,phone)، required gender، nullable age.
- `Sale`: Store CASCADE، seller membership PROTECT، customer SET_NULL، channel/payment/status choices، total snapshot.
- `SaleItem`: Sale CASCADE، Variant PROTECT، positive quantity، price/cost/discount/final snapshots.
- `WantedProduct`: Store CASCADE، optional Product SET_NULL، identity `(store,product_name,size)`، count.
- `WantedCustomerRequest`: Wanted CASCADE، optional Customer/User SET_NULL، time؛ audit هر تقاضا.

`blank` validation/form-level است؛ `null` database-level. `on_delete=PROTECT` حذف Variant/Membership مرجع فروش را متوقف می‌کند؛ `SET_NULL` تاریخچه را با حذف actor/customer نگه می‌دارد؛ `CASCADE` child را حذف می‌کند. `related_name` مسیر reverse مثل `sale.items`, `product.variants`, `store.products` است.

Model method تجاری custom وجود ندارد؛ فقط `__str__`. Custom Manager/QuerySet هم وجود ندارد. قواعد state در service هستند.

---

## 11. PostgreSQL و ERD

```mermaid
erDiagram
    USER ||--o| STORE_MEMBERSHIP : has
    STORE ||--o{ STORE_MEMBERSHIP : contains
    STORE_MEMBERSHIP ||--o{ MEMBERSHIP_PERMISSION : assigned
    PERMISSION ||--o{ MEMBERSHIP_PERMISSION : catalog
    STORE ||--o{ STORE_INVITATION : issues
    USER ||--o{ STORE_INVITATION : invites
    STORE ||--o{ CATEGORY : owns
    STORE ||--o{ PRODUCT : owns
    PRODUCT }o--o{ CATEGORY : categorized
    PRODUCT ||--o{ PRODUCT_VARIANT : has
    PRODUCT_VARIANT ||--o{ INVENTORY_MOVEMENT : ledger
    USER o|--o{ INVENTORY_MOVEMENT : creates
    STORE ||--o{ CUSTOMER : owns
    STORE ||--o{ SALE : owns
    STORE_MEMBERSHIP ||--o{ SALE : sells
    CUSTOMER o|--o{ SALE : buys
    SALE ||--o{ SALE_ITEM : contains
    PRODUCT_VARIANT ||--o{ SALE_ITEM : snapshot_source
    STORE ||--o{ WANTED_PRODUCT : tracks
    PRODUCT o|--o{ WANTED_PRODUCT : optional_reference
    WANTED_PRODUCT ||--o{ WANTED_CUSTOMER_REQUEST : audit
    CUSTOMER o|--o{ WANTED_CUSTOMER_REQUEST : requests
    USER o|--o{ WANTED_CUSTOMER_REQUEST : records
    USER ||--o{ PASSWORD_RESET_CHALLENGE : receives
```

ForeignKey علاوه بر FK constraint معمولاً B-tree index می‌سازد. unique constraintها index یکتا می‌سازند. indexهای explicit فقط در PasswordResetChallenge روی hash/timeها دیده می‌شوند. فیلدهای پرجست‌وجوی `created_at`, status، product name و stock index explicit ندارند؛ فعلاً scale MVP است.

M2M Product-Category جدول میانی با `product_id/category_id` دارد. ORM `.category.set(categories)` join rows را هماهنگ می‌کند. SQL تقریبی tenant lookup:

```sql
SELECT * FROM catalog_product WHERE id = %s AND store_id = %s;
```

Row lock تقریبی:

```sql
SELECT ... FROM catalog_productvariant WHERE id = %s FOR UPDATE OF catalog_productvariant;
```

---

## 12. Django ORM Deep Dive

`QuerySet` یک دستور قابل‌ترکیب و lazy است، نه لزوماً نتیجه. `filter().order_by()` SQL نمی‌فرستد تا iteration، `list()`, serialization، `exists()`, `count()`, `get()`, `aggregate()` یا مشابه اجرا شود.

نمونه‌های واقعی:

- `all()`: Register queryset و `sale.items.all()`.
- `filter()`: تقریباً همهٔ tenant scopeها.
- `exclude()`: uniqueness validation هنگام update Category/Customer.
- `get()`: `get_current_membership()`؛ عمداً `.first()` نیست تا multiple data corruption پنهان نشود.
- `create()`: Store/Sale/Movement.
- `update()`: F-expression wanted count، bulk sale price، revoke invitations.
- `delete()`: فقط draft sale، item، CRUD و membership با قواعد.
- `get_or_create()`: Permission assignment، customer service، wanted aggregation.
- `update_or_create()`: seed migration permission catalog.
- `exists()`: membership، empty sale، uniqueness.
- `count()`: reset rate limits، last manager، reports.
- `first()`: فقط جایی که «جدیدترین challenge یا user optional» معنای مشخص دارد؛ tenancy از آن استفاده نمی‌کند.
- `values()/annotate()`: required checkout quantities، reports.
- `values_list()`: permission code output و migration cleanup.
- `select_related()`: FK join در یک query؛ inventory→product، membership→store.
- `prefetch_related()`: reverse/M2M چندردیفی؛ product variants/categories، sale items.

### N+1

اگر 20 Sale را بگیری و برای هرکدام `items` و برای هر item `variant.product` جدا load شود، query count رشد می‌کند. `prefetch_related("items__variant__product")` جلوی آن را می‌گیرد. `select_related` برای رابطهٔ single-valued و `prefetch_related` برای many-valued مناسب است.

### F و aggregate

`F('wanted_count') + 1` increment را در DB انجام می‌دهد و lost update را کاهش می‌دهد. `Sum/Count/Coalesce` گزارش را بدون آوردن همهٔ rowها به Python می‌سازند. `Coalesce(...,0)` NULL aggregate روی مجموعهٔ خالی را صفر می‌کند.

### Query chaining و traversal

`InventoryMovement.objects.filter(variant__product__store_id=...)` دو FK را traverse می‌کند. Reverse: `customer.sales`, `sale.items`, `variant.inventory_movements`. هر chain QuerySet جدید می‌سازد و قبلی را mutate نمی‌کند.

### سؤالات سنجش فصل

7. چرا `.get()` برای membership از `.first()` امن‌تر است؟
8. چه زمانی `products.filter(...).prefetch_related(...)` واقعاً query می‌زند؟
9. چرا `select_related('items')` برای Sale درست نیست؟

---

## 13. Migrations

`makemigrations` اختلاف model state و migration state را به فایل Python تبدیل می‌کند؛ `migrate` operationها را به SQL روی DB اعمال و history را ثبت می‌کند.

Flow: Model edit → `makemigrations` → review operation/data migration → `migrate` → PostgreSQL schema/data.

Migrationهای مهم:

- `stores.0004`: data cleanup عضویت تکراری؛ اگر membership اضافی توسط Sale PROTECT شده باشد صریحاً fail می‌کند.
- `stores.0005`: unique membership per user.
- `stores.0006`: unique permission code و seed catalog با `update_or_create`.
- `stores.0007`: invitation schema، check/partial unique و backfill default permissions.
- `customers.0002`: gender required را ابتدا با `male` backfill و default دائمی را حذف می‌کند.
- `sales.0003/0005`: typo rename بدون از دست رفتن data.
- `sales.0006`: `unit_cost` snapshot را از price موجود Variant backfill می‌کند.
- `users.0002`: OTP challenge و indexها.

Data migration از historical model با `apps.get_model()` استفاده می‌کند؛ import مستقیم model فعلی ممکن است آینده migration را بشکند. قبل از commit: `manage.py makemigrations --check --dry-run`.

---

## 14. JWT Authentication Deep Dive

JWT سه بخش base64url-separated دارد: Header (alg/type)، Payload (claims مثل `user_id`, `exp`, `token_type`) و Signature. Payload رمزگذاری محرمانه نیست؛ secret را داخل آن نگذار. Signature با HS256 و `SECRET_KEY` دستکاری را کشف می‌کند.

تنظیم واقعی: access=15 دقیقه، refresh=7 روز، rotation و blacklist after rotation، `CHECK_REVOKE_TOKEN=True`، Bearer header، user claim `user_id`. token blacklist app در `INSTALLED_APPS` است.

### Login end-to-end

React `authApi.login` → `apiRequest(... allowRefresh=false)` → `LoginView` → SimpleJWT default serializer → username/password authenticate → Django `check_password` → refresh و access → frontend `tokenStore.set()` در `sessionStorage` → `/users/me/` → AuthContext.

### Authenticated request

`Authorization: Bearer <access>` → `JWTAuthentication` → parse header → signature/type/expiry/revoke check → user lookup → `request.user` → `IsAuthenticated` → capability permission → view.

### Refresh

در 401، `apiRequest` اگر refresh دارد، یک shared `refreshPromise` می‌سازد تا requestهای هم‌زمان چند refresh نسازند. `/auth/token/refresh/` refresh قبلی را rotate/blacklist و access جدید می‌دهد؛ client refresh جدید را هم ذخیره می‌کند. retry فقط یک بار است. شکست refresh tokenها را clear و `auth:expired` dispatch می‌کند.

### Logout

`LogoutView` refresh را blacklist می‌کند و حتی token invalid را 204 می‌دهد؛ access موجود تا expiry ممکن است معتبر بماند، مگر revoke/password-change claim behavior آن را رد کند. Frontend همیشه local tokens را finally پاک می‌کند. JWT ذاتاً stateless است ولی blacklist، outstanding-token state در DB اضافه می‌کند.

---

## 15. User Model و Password Security

`users.User` از `AbstractUser` ارث می‌برد؛ بنابراین custom کامل از `AbstractBaseUser` نیست و machinery استاندارد username/password/groups را نگه می‌دارد. `AUTH_USER_MODEL='users.User'` از ابتدا تنظیم شده است.

`User.objects.create_user()` داخل manager استاندارد `set_password()` را صدا می‌زند. `set_password` raw password را با hasher configured به رشتهٔ algorithm$salt$hash تبدیل می‌کند؛ `check_password()` hash candidate را constant-time compare و در صورت نیاز upgrade می‌کند. تست `test_registration_hashes_password` این رفتار را اثبات می‌کند. در test settings فقط برای سرعت MD5 hasher است؛ Production validator/hasher Django است.

Register و invitation از `validate_password()` استفاده می‌کنند. change/reset نیز دوباره server-side validate می‌شوند. ذخیرهٔ `User(password=raw)` یا `.update(password=raw)` catastrophic است چون login و امنیت hash را می‌شکند.

Password reset: شماره و IP hash، OTP hash، TTL 300 ثانیه default، 5 attempt، challenge single-use، row lock و token blacklist پس از موفقیت. پاسخ request برای account موجود/ناموجود یکسان است تا enumeration ندهد.

---

## 16. Authentication در برابر Authorization

Authentication: SimpleJWT هویت را تعیین می‌کند. Authorization: DRF permissions و tenant-scoped query تعیین می‌کنند چه کار/شیئی مجاز است.

`REST_FRAMEWORK.DEFAULT_PERMISSION_CLASSES=IsAuthenticated` fallback است، ولی viewها صریح‌اند. Public viewها هم `permission_classes=[AllowAny]` و هم `authentication_classes=[]` می‌گذارند.

`stores.permissions.HasPermission.has_permission()` membership را resolve می‌کند؛ manager همیشه true، employee با `MembershipPermission.objects.filter(...code).exists()`. `CanManageMembers` حتی capability row را قبول نمی‌کند و role manager را لازم دارد. `has_object_permission()` custom وجود ندارد؛ object security با `get_queryset()` scope پیاده شده است.

Capabilityها: `manage_catalog`, `view_inventory`, `manage_inventory`, `create_sale`, `view_sales`, `manage_customers`, `manage_wanted`, `view_dashboard`, `manage_members`. `ROLE_PERMISSIONS` defaults را می‌سازد؛ role change defaultهای جدید را اضافه می‌کند ولی customهای قبلی را حذف نمی‌کند.

---

## 17. Middleware

Order واقعی:

1. `SecurityMiddleware`
2. `RequestLogMiddleware` (در Production WhiteNoise قبل از آن insert می‌شود)
3. `CorsMiddleware`
4. Session
5. Common
6. CSRF
7. AuthenticationMiddleware
8. Messages
9. XFrameOptions

Request top-down و Response reverse عبور می‌کند. Custom middleware `X-Request-ID` معتبر تا 128 char را می‌پذیرد یا UUID می‌سازد، duration/status/path را log و header را response می‌کند. Body، Authorization و phone را log نمی‌کند.

JWT authentication مربوط به DRF است و بعد از Django middleware، داخل view dispatch اجرا می‌شود. CSRF برای Bearer token API معمولاً اعمال نمی‌شود چون SimpleJWT session authentication نیست؛ admin/session همچنان CSRF دارد. CORS browser policy است، نه authentication.

---

## 18. Validation

چهار سطح:

1. **Serializer**: shape/type و UX error؛ مثل regex phone، positive batch quantity، scoped PK.
2. **Model field**: max length/type/choice metadata؛ `full_clean()` خودکار روی `.save()` اجرا نمی‌شود.
3. **DB constraint**: unique membership، pending invite، product-size؛ آخرین دفاع و concurrency-safe.
4. **Business service**: transition چندمدلی؛ stock کافی، draft-only، discount، same Store.

Validation با Business Rule فرق دارد: «quantity integer است» schema validation؛ «این sale هنوز draft است» business rule. Rule حساس باید در service و transaction باشد، نه فقط serializer؛ چون caller دیگری می‌تواند serializer را دور بزند.

مثال دفاع چندلایه: Variant create size را trim/nonblank می‌کند، service IntegrityError unique race را به field-level 400 تبدیل می‌کند، DB unique(product,size) تضمین نهایی است.

---

## 19. Business Logic

Serviceهای اصلی:

- `stores.services`: membership resolution، defaults، store/member/invitation lifecycle.
- `catalog.services`: create/update catalog و bulk price.
- `inventory.services`: تنها مسیر مجاز stock mutation و batch purchase.
- `sales.services`: sale state machine و totals.
- `wanted.services`: aggregate counter + audit.
- `users.services`: password change/reset.
- `dashboard.services.*`: read-only analytical logic.

Signal وجود ندارد؛ بنابراین side effect مخفی در `post_save` نداریم. مزیت: flow از view به service قابل Trace است. Generic Customer/Wanted detail update مستقیم serializer/model است چون state transition پیچیده‌ای ندارد؛ ولی concernهای constraint در review آمده است.

---

## 20. Transactions و Concurrency

`transaction.atomic()` یعنی یا تمام writeهای block commit یا در exception rollback. Nested atomic معمولاً savepoint/outer transaction می‌شود. `select_for_update()` row را تا پایان transaction lock می‌کند و فقط در transaction واقعی معنا دارد.

نقاط atomic: store+manager creation، membership create/update/delete، invitations، password flows، movement/batch، sale create/item/delete/update/checkout/cancel، wanted increment و variant unique handling.

Lock strategy:

- checkout: Sale سپس Variantها به ID مرتب؛ کاهش deadlock و جلوگیری oversell.
- movement: Variant lock؛ جلوگیری lost stock update.
- batch: Product سپس variants؛ serialization ایجاد سایز یکسان.
- invitation/reset: one-time row lock؛ مصرف دوباره ناممکن.
- role/delete: Store lock، سپس membership؛ last manager race کنترل می‌شود.

Tests از `TransactionTestCase` و thread برای batch، checkout، wanted، invite و OTP استفاده می‌کنند؛ `TestCase` عادی برای lock concurrency کافی نیست چون خودش transaction wrapper دارد.

Concern کم‌اولویت: `cancel_sale()` itemها را با order صریح نمی‌گیرد؛ cancellation هم‌زمان Saleهای مختلف با Variantهای مشترک از نظر نظری می‌تواند lock order متفاوت بسازد. PostgreSQL deadlock detector یکی را rollback می‌کند؛ order صریح robustness را بیشتر می‌کند.

---

## 21. Error Handling

Custom global exception handler وجود ندارد؛ DRF handler استاندارد کار می‌کند:

- `serializers.ValidationError`/DRF `ValidationError` → 400 JSON.
- `Http404`/`get_object_or_404` → 404.
- permission false → 403؛ authentication failure → 401.
- `TokenError` logout swallow می‌شود تا idempotent باشد.
- `InvitationError` دستی به `{detail,code}` و 404 فقط برای invalid، 400 برای بقیه map می‌شود.
- `PasswordResetError` request rate-limit→429 و confirm→400.
- `DatabaseError` فقط readiness گرفته و 503 می‌شود.
- `IntegrityError` در variant create/update و invite registration handle شده؛ همهٔ constraint pathها handle نشده‌اند.

Exception پیش‌بینی‌نشده با DEBUG false به 500 می‌رود و Production logger/Sentry احتمالی آن را ثبت می‌کنند. `DoesNotExist` در tenant resolver به domain error و سپس اغلب 404 تبدیل می‌شود.

---

## 22. HTTP Status Codes

| Code | مثال واقعی | ارزیابی |
|---|---|---|
| 200 | login، list/detail، complete/cancel، PATCH | مناسب |
| 201 | register/store/product/movement/invite registration | مناسب |
| 202 | password reset request | مناسب چون delivery async/external outcome افشا نمی‌شود |
| 204 | logout، password change، delete/revoke | مناسب |
| 400 | validation/business transition/invite expired | مناسب؛ برخی error زبان/shape یکدست نیست |
| 401 | no/expired/blacklisted JWT | مناسب |
| 403 | capability/manager denial | مناسب |
| 404 | object cross-tenant یا invalid invite token | مناسب برای جلوگیری leakage |
| 429 | password reset/rate throttle | مناسب |
| 503 | readiness DB unavailable | مناسب |
| 409 | در کد استفاده نشده | **Not Implemented**؛ conflictها فعلاً غالباً 400 هستند |
| 500 | فقط failure پیش‌بینی‌نشده | نباید business response عادی باشد |

---

## 23. Feature-by-Feature Deep Trace

برای جلوگیری از تکرار، هر Feature دقیقاً template خواسته‌شده را فشرده ولی کامل دنبال می‌کند.

### Feature: Owner Registration و Store Onboarding

**Feature Goal:** User و سپس Store+manager.  
**User Action:** ثبت‌نام، login، نام فروشگاه.  
**Frontend Request:** `register`، `login`، `createStore`.  
**Endpoint:** POST users/register، auth/login، stores.  
**URL Resolution:** config→users یا direct auth/store include.  
**Authentication:** register/login public؛ store JWT.  
**Authorization:** Store create فقط authenticated؛ serializer عضویت قبلی را رد می‌کند.  
**Input Data:** username/full_name/phone/password؛ سپس name.  
**Serializer:** `RegisterSerializer`, SimpleJWT serializer, `StoreSerializer`.  
**View:** `RegisterView`, `LoginView`, `StoreCreateView`.  
**Business Logic:** create_user؛ `create_store_with_membership`.  
**ORM Queries:** unique checks/INSERT user؛ INSERT store/membership/default assignments.  
**PostgreSQL Reads/Writes:** چند جدول در یک atomic store transaction.  
**Response:** 201 user، 200 tokens، 201 store.  
**Failure Cases:** weak password، duplicate username/phone، second store.  
**Files Involved:** users/stores serializers/views/services/models.  
**How To Debug:** response field، DB user/membership، server logs.  
**Security Notes:** password write-only+hashed؛ role از signup client پذیرفته نمی‌شود.  
**Performance Notes:** default permission assignment چند get_or_create query دارد، اما فقط onboarding.  
**Backend Lesson:** identity و tenancy را دو مرحلهٔ صریح نگه دار.

### Feature: Employee Invitation

**Feature Goal:** ورود phone-bound، single-use، 7-day employee.  
**User Action:** manager لینک می‌سازد؛ employee preview/register یا login+accept.  
**Frontend Request:** invitations API module.  
**Endpoint:** list/create/revoke/preview/register/accept.  
**URL Resolution:** stores include به پنج invitation view.  
**Authentication:** management JWT؛ preview/register public؛ accept JWT.  
**Authorization:** management manager-only؛ invite role seller/admin.  
**Input Data:** phone/role یا username/full_name/password.  
**Serializer:** invitation/preview/registration/token.  
**View:** `StoreInvitation*View`.  
**Business Logic:** SHA-256 token، revoke previous pending، lock، phone match، membership create، consume.  
**ORM Queries:** Store lock، invitation update/insert، User/membership checks.  
**PostgreSQL Reads/Writes:** partial unique و role check؛ atomic consume.  
**Response:** raw token فقط create؛ preview masked؛ JWT registration.  
**Failure Cases:** invalid/expired/revoked/used/mismatch/already_member/account_exists.  
**Files Involved:** stores models/services/api؛ frontend InvitePage/API.  
**How To Debug:** hash input token با service، status/expiry، stable code، membership.  
**Security Notes:** raw token DB ندارد؛ preview account existence نمی‌دهد؛ throttled.  
**Performance Notes:** pending list unpaginated؛ برای MVP کوچک قابل‌قبول.  
**Backend Lesson:** one-time token باید hash، expiry، lock و atomic consumption داشته باشد.

### Feature: Catalog و Variant

**Feature Goal:** product identity، category، سایز و قیمت.  
**User Action:** CRUD و bulk sale price.  
**Frontend Request:** `productApi.ts`.  
**Endpoint:** catalog routes.  
**URL Resolution:** config→catalog.urls.  
**Authentication/Authorization:** JWT + manage_catalog.  
**Input Data:** product/categories؛ variant size/prices؛ sale_price bulk.  
**Serializer:** Product/Variant/Category/Price serializers.  
**View:** generic list/detail/create و custom patch.  
**Business Logic:** services create/update و category set.  
**ORM Queries:** filter/search/annotate stock، prefetch; bulk `.update()`.  
**PostgreSQL Reads/Writes:** Product، M2M، Variant؛ unique constraints.  
**Response:** nested variants؛ paginated lists.  
**Failure Cases:** cross-store category/product، duplicate/blank size، bad filter/order، no variants.  
**Files Involved:** catalog/* و tests.  
**How To Debug:** serializer field queryset، generated SQL، constraint.  
**Security Notes:** relation inputs tenant-scoped؛ stock read-only.  
**Performance Notes:** prefetch جلوی N+1؛ aggregate stock در DB.  
**Backend Lesson:** catalog identity را از stock event جدا کن.

### Feature: Inventory Entry و Batch Purchase

**Feature Goal:** stock balance + immutable-ish movement history.  
**User Action:** purchase/adjustment یا shipment چندسایزی.  
**Frontend Request:** inventory API.  
**Endpoint:** movement create/batch/list/history.  
**URL Resolution:** inventory.urls.  
**Authentication:** JWT.  
**Authorization:** manage_inventory؛ batch علاوه‌برآن manage_catalog؛ read view_inventory.  
**Input Data:** scoped variant، signed quantity، allowed type، note؛ batch items.  
**Serializer:** movement/batch serializers.  
**View:** create/generic/list.  
**Business Logic:** `create_inventory_movement`, `create_batch_purchase`.  
**ORM Queries:** variant `FOR UPDATE`، stock UPDATE، movement INSERT.  
**PostgreSQL Reads/Writes:** atomic balance+ledger.  
**Response:** movement 201 یا batch item state.  
**Failure Cases:** zero/wrong sign، negative final stock، cross-store، missing new-size prices، duplicate size.  
**Files Involved:** inventory/*، catalog service، tests concurrency.  
**How To Debug:** compare `current_stock` with `Sum(movements.quantity)`، inspect transaction rollback.  
**Security Notes:** manual `sale` type serializer نمی‌پذیرد.  
**Performance Notes:** history select_related؛ pagination.  
**Backend Lesson:** derived balance را همراه audit در یک transaction تغییر بده.

### Feature: Sale Draft → Checkout → Cancel

**Feature Goal:** invoice state machine و stock-safe checkout.  
**User Action:** draft، add/edit/delete lines، complete، cancel.  
**Frontend Request:** sales API.  
**Endpoint:** sales routes.  
**URL Resolution:** sales.urls.  
**Authentication/Authorization:** JWT؛ create_sale برای mutation، view_sales برای read.  
**Input Data:** customer/channel/payment؛ variant/qty/discount.  
**Serializer:** SaleCreate، SaleItem create/update، Sale response.  
**View:** create/list/detail/item/complete/cancel.  
**Business Logic:** sales services.  
**ORM Queries:** Sale lock، aggregate duplicate variant، ordered Variant locks، movement writes.  
**PostgreSQL Reads/Writes:** price/cost snapshot، total، status، inventory ledger.  
**Response:** draft/item؛ complete/cancel message.  
**Failure Cases:** non-draft edit، empty، bad discount، insufficient stock، cross-store relation.  
**Files Involved:** sales/*، inventory service، tests.  
**How To Debug:** Sale status/items/total، snapshots، movements note `Sale #id`.  
**Security Notes:** cross-tenant sale 404 و variant input scoped.  
**Performance Notes:** list/detail prefetch؛ checkout query count از consistency مهم‌تر است.  
**Backend Lesson:** state transition و resource mutation را atomic و idempotency-aware طراحی کن.

### Feature: Customers

**Feature Goal:** CRUD و purchase aggregate.  
**User Action:** list/search/filter/create/update/delete.  
**Frontend Request:** customersApi.  
**Endpoint:** customers list/detail.  
**URL Resolution:** customers.urls.  
**Authentication/Authorization:** JWT + manage_customers.  
**Input Data:** name/phone/gender/age.  
**Serializer:** CustomerSerializer.  
**View:** generic list/detail.  
**Business Logic:** direct serializer save؛ list annotation.  
**ORM Queries:** tenant filter، Q search، range، Sum completed items.  
**PostgreSQL Reads/Writes:** unique store+phone.  
**Response:** paginated Customer + total.  
**Failure Cases:** duplicate phone، invalid gender/age/range، cross-store 404.  
**Files Involved:** customers/* و sales relationship.  
**How To Debug:** inspect annotation SQL and sale statuses.  
**Security Notes:** phone PII؛ logging scrub policy مهم.  
**Performance Notes:** aggregate per list query؛ index concern در scale.  
**Backend Lesson:** computed response field لزوماً model column نیست.

### Feature: Wanted Demand

**Feature Goal:** aggregate تقاضا و ثبت هر request.  
**User Action:** ثبت/جست‌وجو/فیلتر/CRUD.  
**Frontend Request:** wantedApi.  
**Endpoint:** wanted list/detail.  
**URL Resolution:** wanted.urls.  
**Authentication/Authorization:** JWT + manage_wanted.  
**Input Data:** product optional، customer optional، name/brand/size.  
**Serializer:** WantedSerializer scoped relations.  
**View:** list/create/detail.  
**Business Logic:** create_wanted برای create؛ generic update/delete.  
**ORM Queries:** get_or_create + F increment + audit insert.  
**PostgreSQL Reads/Writes:** unique identity و child request.  
**Response:** counter جدید.  
**Failure Cases:** cross-store relation، bad filters/date، update collision concern.  
**Files Involved:** wanted/*.  
**How To Debug:** Wanted count در برابر customer_requests count.  
**Security Notes:** tenant scope دو لایه.  
**Performance Notes:** top 10 order by count؛ index در scale مفید است.  
**Backend Lesson:** counter denormalized را با atomic DB expression نگه دار.

### Feature: Dashboard و Reports

**Feature Goal:** metrics completed sales و inventory valuation.  
**User Action:** dashboard یا range report.  
**Frontend Request:** dashboardApi.  
**Endpoint:** dashboard و reports.  
**Authentication/Authorization:** JWT + view_dashboard.  
**Input Data:** optional dates، max 90-day span.  
**Serializer:** query + response serializers.  
**View:** two APIViews.  
**Business Logic:** query services.  
**ORM Queries:** aggregate sales/items جدا، daily/channel/product، inventory values.  
**PostgreSQL Reads/Writes:** read-only.  
**Response:** structured JSON.  
**Failure Cases:** reverse/too-large date، no membership.  
**Files Involved:** dashboard/api و services.  
**How To Debug:** completed status/range/timezone، compare raw aggregates.  
**Security Notes:** Store در تمام queryها.  
**Performance Notes:** چند aggregate query ثابت؛ cache ندارد.  
**Backend Lesson:** aggregate parent و child را جدا کن تا join multiplication مبلغ را دوبرابر نکند.

---

## 24. Database Performance Review

| Finding | رفتار فعلی/هزینه | راه بهتر | Priority |
|---|---|---|---|
| membership query تکراری | permission، view و serializer ممکن است هرکدام `get_current_membership` بزنند | cache per-request بعد از authentication، فقط اگر profiling نیاز را ثابت کرد | Medium |
| unpaginated invitations | همهٔ pendingها array | pagination در scale؛ فعلاً تیم کوچک | Low |
| report چند query | هر request چند aggregate کامل می‌زند | index/date و بعد cache/materialization فقط با workload واقعی | Low-Medium |
| indexes محدود | search/date/status و top wanted index explicit ندارند | `EXPLAIN ANALYZE` و indexهای composite متناسب query | Medium در رشد داده |
| password token blacklist loop | یک query iterator + get_or_create برای هر token | bulk strategy؛ تعداد token معمولاً کوچک | Low |
| Product/Sale serialization | prefetch درست استفاده شده | حفظ شود؛ حذف آن N+1 می‌سازد | Implemented well |
| inventory/history | select_related درست و pagination | حفظ شود | Implemented well |

`count()` بی‌مورد عمده دیده نشد؛ countهای last-manager/rate-limit/report هدفمندند. Querysetهای business list همگی pagination دارند جز invitation. Cache و queue در پروژه وجود ندارد؛ نباید وجودشان را فرض کرد.

---

## 25. Security Review

| موضوع | وضعیت | شواهد/ریسک |
|---|---|---|
| JWT signature/expiry | Implemented | HS256، 15m/7d |
| refresh rotation/blacklist | Implemented | SimpleJWT blacklist |
| logout revocation | Partially Implemented | refresh revoked؛ access تا expiry |
| password hashing/validation | Implemented | create_user/set_password/validators |
| tenant authorization/IDOR | Implemented | scoped querysets + tests؛ relation service checks |
| role/capability | Implemented | HasPermission/CanManageMembers |
| invitation token storage | Implemented | SHA-256 only، one-use/lock |
| OTP secrecy/enumeration | Implemented | hashes + generic response |
| CORS | Implemented | explicit origins؛ env correctness Unverified |
| CSRF | Not Applicable برای Bearer API | admin/session همچنان protected |
| SQL injection | Implemented by ORM | no dynamic raw SQL جز constant `SELECT 1` |
| secrets | Implemented in Production config | local insecure default فقط dev؛ cloud env Unverified |
| DEBUG/hosts/HTTPS | Implemented | production guards/security flags |
| file uploads | Not Applicable | FileField/upload endpoint وجود ندارد |
| rate limiting | Partially Implemented | DRF scoped throttle + DB OTP limits؛ default LocMem cache per process است |
| brute-force | Partially Implemented | login 10/min، اما per-process cache و proxy identity behavior باید سنجیده شود |
| sensitive logging/Sentry | Implemented/Partial | request middleware body/header را log نمی‌کند؛ scrub list هست |
| frontend token storage | Potential Risk | sessionStorage بهتر از local persistence است ولی در XSS قابل‌خواندن است |
| X-Forwarded-For | Potential Risk | `_client_ip` اولین مقدار را trust می‌کند؛ باید proxy trusted overwrite را تضمین کند |
| CSP/XSS frontend | Unverified / Needs Confirmation | backend config CSP ندارد؛ static frontend جداست |

SQL injection: ORM parameter binding مانع تزریق از search/filter می‌شود؛ whitelisted ordering نیز خوب است. هیچ rate limit سراسری برای همهٔ business endpoints نیست؛ در MVP الزام قطعی کد نیست.

---

## 26. Code Quality و Architecture Review

### BUG — Customer aggregate با `distinct=True`

- **File:** `customers/api/views.py`, annotation `Sum('sales__items__quantity', distinct=True)`
- **Relevant code:** Sum روی مقدار quantity به‌صورت DISTINCT.
- **Issue:** اگر دو SaleItem completed برای یک customer هر دو quantity=2 داشته باشند، SQL `SUM(DISTINCT quantity)` فقط یک 2 را جمع می‌زند.
- **Why it matters:** `total_items_purchased` کمتر از واقعیت می‌شود.
- **Severity:** Medium.
- **Suggested improvement:** `distinct=True` را بردار و test با quantityهای برابر در چند item اضافه کن؛ join فعلی مسیر مستقیمی دارد و duplicate join اضافی نشان داده نشده است.

### BUG — قیمت منفی در create/update Variant قابل پذیرش است

- **File:** `catalog/models.py`, `catalog/api/serializers.py`
- **Relevant code:** DecimalFieldهای purchase/sale بدون `MinValueValidator`/`min_value`.
- **Issue:** bulk sale price منفی را رد می‌کند ولی create/update variant نه.
- **Why:** report valuation و business meaning خراب می‌شود.
- **Severity:** Medium.
- **Suggested improvement:** serializer + DB CheckConstraint برای هر دو price و migration/test.

### BUG — برخی unique/protected conflictها ممکن است 500 شوند

- **File:** `wanted/api/views.py`, `catalog/api/views.py`
- **Relevant code:** generic update/create روی unique identity؛ delete روی Variant/Product با protected SaleItem.
- **Issue:** Wanted update به tuple موجود یا category create race `IntegrityError` handle عمومی ندارد؛ delete referenced variant می‌تواند `ProtectedError` بدهد.
- **Why:** conflict قابل‌پیش‌بینی نباید 500 شود.
- **Severity:** Medium-Low.
- **Suggested improvement:** field-level validation + catch narrow DB exception و 400/409 contract.

### SECURITY ISSUE — throttle auth در چند worker process-local است

- **File:** `config/settings/base.py`, `docker/start.sh`
- **Relevant code:** throttle scopes تعریف شده ولی `CACHES` مشترک تعریف نشده؛ Gunicorn 2 worker.
- **Issue:** Django cache default LocMem بین workerها مشترک نیست؛ limit تقریبی و قابل دورزدن‌تر است.
- **Why:** login/invite abuse protection ضعیف‌تر از عدد اسمی است.
- **Severity:** Medium برای production واقعی.
- **Suggested improvement:** Redis/shared cache یا DB-backed limiter؛ OTP خودش DB rate limit اضافه دارد.

### SECURITY ISSUE — اعتماد مستقیم به X-Forwarded-For در OTP

- **File:** `users/api/views.py::_client_ip`
- **Issue:** اولین header value بدون trusted-proxy validation استفاده می‌شود.
- **Why:** اگر edge header را sanitize نکند، attacker IP rate bucket را spoof می‌کند.
- **Severity:** Medium-Low؛ وابسته به Render behavior (**Needs Confirmation**).
- **Suggested improvement:** policy مشخص trusted proxy یا REMOTE_ADDR middleware.

### PERFORMANCE ISSUE — membership resolution تکراری

- **File:** permission/view/serializerهای متعدد.
- **Issue:** یک request می‌تواند membership را چندبار query کند.
- **Why:** overhead ثابت روی تقریباً همهٔ endpoints.
- **Severity:** Low-Medium.
- **Suggested improvement:** بعد از profiling، memoize روی `request`؛ invariant `.get()` حفظ شود.

### DESIGN WEAKNESS — حذف Variant می‌تواند movement ledger را cascade کند

- **File:** `InventoryMovement.variant on_delete=CASCADE`.
- **Issue:** Variant بدون SaleItem قابل حذف است و audit inventory آن هم حذف می‌شود.
- **Why:** auditability تاریخی محدود می‌شود.
- **Severity:** Medium بسته به الزام محصول.
- **Suggested improvement:** تصمیم محصول برای soft-delete/PROTECT؛ وضعیت فعلی را به‌اشتباه immutable ledger ننام.

### MAINTAINABILITY ISSUE — error language/shape ناهمگون

- **File:** service/viewهای مختلف.
- **Issue:** فارسی/انگلیسی، string/list/dict مخلوط.
- **Why:** frontend mapping و debugging سخت‌تر.
- **Severity:** Low.
- **Suggested improvement:** قرارداد error code تدریجی، بدون abstraction بزرگ.

### MAINTAINABILITY ISSUE — `dashboard/services/services.py` ظاهراً legacy و استفاده‌نشده

- **Issue:** typoهای `data_range/summery` و هیچ import در view فعلی.
- **Severity:** Low.
- **Suggested improvement:** فقط پس از تأیید references حذف یا deprecate؛ این handbook حذف نکرد.

### STYLE/PREFERENCE — نام M2M مفرد `category`

- **File:** `catalog/models.py`.
- **Issue:** رابطه many است ولی model name مفرد؛ API آن را `categories` map می‌کند.
- **Severity:** Low.
- **Suggested improvement:** rename فقط اگر migration/API cost ارزش دارد؛ برای MVP ضروری نیست.

---

## 27. Django Anti-Patterns

- **Fat Views:** عمدتاً خیر؛ filter parsing در list views نسبتاً زیاد ولی HTTP concern است.
- **Fat Models:** خیر؛ modelها بسیار thin هستند.
- **Business logic در serializer:** محدود به validation؛ مناسب.
- **Circular imports:** مورد runtime آشکار دیده نشد؛ dependency graph جهت‌دار است.
- **Repeated ORM:** membership تکراری واقعاً وجود دارد.
- **Missing transactions:** core sensitive flows پوشش خوب دارند؛ generic unique conflicts concern بالا.
- **Hidden side effects/signals:** signal وجود ندارد.
- **Incorrect permissions/direct unscoped objects:** core endpoints tenant tests دارند؛ مورد cross-store بحرانی مشاهده نشد.
- **N+1:** prefetch/select_related در listهای اصلی اعمال شده است.
- **Hard-coded settings:** thresholdها settings هستند؛ پیام‌ها و role codes طبیعی‌اند.
- **Secrets in code:** Production secret ندارد؛ development defaults غیرواقعی‌اند.

---

## 28. Debugging Handbook

### 500 Internal Server Error

1. `X-Request-ID` response را بردار؛ Production JSON log همین ID را دارد.
2. route/view را از Route Map پیدا کن.
3. با همان payload در local DEBUG reproduce کن.
4. serializer `is_valid` در مقابل service/DB را جدا کن.
5. `IntegrityError/ProtectedError/KeyError` و Sentry event را ببین.
6. transaction rollback را با refresh DB بررسی کن؛ 500 نباید partial write بیرون atomic بگذارد.

### 400 Validation Error

response field و shape را بخوان؛ سپس serializer field/`validate_*`، بعد service ValidationError. برای relation ID بررسی کن queryset با Store فعلی scope شده باشد. مثال inventory variant cross-store عمداً 400 است.

### 401

Authorization header، prefix `Bearer`، exp/access type، sessionStorage، blacklist و user active را بررسی کن. Network tab را برای refresh و retry ببین.

### 403

User authenticated است؛ `request.user`، membership role، assignment code و permission class view را بررسی کن. member management فقط manager است حتی اگر `manage_members` row به seller بدهی.

### 404

Route slash/ID، membership، و tenant-scoped `get_queryset()` را بررسی کن. 404 cross-store یک رفتار امنیتی است، نه لزوماً نبود global object.

### JWT expired / refresh failure

Access expiry عادی است؛ client باید refresh کند. اگر refresh 401 است، rotation race، blacklist، password change/logout، 7-day expiry یا token overwrite را بررسی کن. shared refreshPromise باید concurrent callها را coalesce کند.

### DB connection failure

`/health/live/` ممکن است 200 و `/ready/` 503 باشد. `DATABASE_URL`, hostname/port (local host 5433 در Compose، container 5432)، credentials، service health و connection limits را ببین.

### IntegrityError

constraint name را از PostgreSQL exception بگیر؛ migration applied؟ service آن را catch می‌کند؟ transaction block شکسته را تا خروج atomic query نکن. unique membership/size/phone/invite را map کن.

### Migration issue

`showmigrations`، `makemigrations --check`، `migrate --plan`، dependency graph و table `django_migrations`. migration applied را هرگز دستی rewrite نکن. backup migration artifacts ignored را با tracked files اشتباه نگیر.

### Wrong queryset result

membership.store_id، chain filter order، Q parentheses، status/date timezone، annotation join multiplicity و lazy evaluation را بررسی کن. `print(qs.query)` و `connection.queries` فقط در debug.

### CORS / Frontend cannot call Backend

فرق CORS و network را مشخص کن: browser console و preflight OPTIONS، `VITE_API_BASE_URL`، dev proxy، `CORS_ALLOWED_ORIGINS` exact scheme/host/port، HTTPS mixed content، backend readiness و trailing slash.

---

## 29. Django Shell Exercises

```python
from users.models import User
from stores.models import StoreMembership
from catalog.models import Product, ProductVariant
from inventory.models import InventoryMovement
from sales.models import Sale, SaleItem
from django.db.models import Sum, Prefetch

u = User.objects.get(username="...")
m = u.memberships.select_related("store").get()
products = Product.objects.filter(store=m.store).prefetch_related("variants", "category")
list(products)                         # اینجا QuerySet evaluate می‌شود

v = ProductVariant.objects.select_related("product").get(pk=1)
v.product.store_id == m.store_id
v.inventory_movements.order_by("-created_at")[:10]

Sale.objects.filter(store=m.store, status="completed").prefetch_related(
    "items__variant__product"
)

InventoryMovement.objects.filter(
    variant__product__store=m.store
).values("variant_id").annotate(net=Sum("quantity"))
```

تمرین write را فقط روی DB development انجام بده:

```python
from inventory.services import create_inventory_movement
movement = create_inventory_movement(
    store=m.store, variant=v, quantity=1,
    movement_type="purchase", user=u, note="shell exercise"
)
movement.refresh_from_db()
# حذف مستقیم movement stock را برنمی‌گرداند؛ برای همین در دادهٔ مهم انجام نده.
```

تمرین‌های مفهومی: تفاوت `qs` و `list(qs)`، reverse relation، تعداد query با/بدون prefetch، create/update/delete Customer test، و rollback داخل `transaction.atomic()`.

---

## 30. Frontend برای Backend Developer

Frontend جداگانه React 19 + TypeScript 6 + Vite 8 + React Router 7 + TanStack Query 5 + React Hook Form/Zod است. API calls در `src/features/*/*Api.ts` و wrapper در `src/lib/api.ts` هستند. Base URL برابر `VITE_API_BASE_URL ?? '/api/v1'`؛ Vite `/api` را local به `127.0.0.1:8000` proxy می‌کند.

Token key `inventory.auth.tokens` در `sessionStorage` است. `apiRequest` Authorization را attach، JSON/error را normalize، 401 را refresh و یک بار retry می‌کند. `AuthProvider` `/users/me/` را bootstrap می‌کند. AuthGate/PermissionGate UX route guard هستند.

Feature mapping دقیق: auth→users/auth/stores؛ products→catalog؛ inventory→inventory؛ sales→sales؛ customers→customers؛ wanted→wanted؛ dashboard→dashboard؛ members/invitations→stores.

```mermaid
sequenceDiagram
    participant UI as React UI
    participant API as apiRequest
    participant DJ as Django/DRF
    participant DB as PostgreSQL
    UI->>API: featureApi(input)
    API->>DJ: HTTP + Bearer access
    DJ->>DB: tenant-scoped ORM
    DB-->>DJ: rows/commit
    DJ-->>API: JSON/status
    alt access expired
      API->>DJ: refresh token
      DJ-->>API: rotated tokens
      API->>DJ: retry once
    end
    API-->>UI: typed data or ApiError
```

---

## 31. Backend Concepts Learned From This Project

| Concept | General | Django | This Project |
|---|---|---|---|
| HTTP/REST | request/response resources | DRF views/status | `/api/v1/...` JSON |
| Routing | URL→handler | `path/include` | `config/urls.py` + app urls |
| Middleware | cross-cutting pipeline | MIDDLEWARE callable | security/CORS/request ID |
| Serialization | wire↔Python | Serializer | scoped relation inputs/nested output |
| Validation | reject invalid state | fields/validate/errors | size، stock، discount، dates |
| ORM/QuerySet | object query abstraction | lazy SQL builder | tenant filters/aggregates/locks |
| Relational DB | tables/keys/constraints | models/migrations | Store graph و unique rules |
| Foreign Key | entity relationship | ForeignKey/on_delete | Sale→Store، Item→Variant |
| Authentication | prove identity | JWTAuthentication | SimpleJWT |
| Authorization | allowed action/object | permissions/querysets | capability + Store scope |
| Transaction | all-or-nothing | atomic | checkout/batch/invite |
| Concurrency | simultaneous mutation | select_for_update/F | no oversell/lost count |
| Migration | schema versioning | migration operations | data cleanup/backfill |
| Index | faster lookup/order | db_index/unique/FK | OTP hashes و constraints |
| Error Handling | failure→contract | DRF handler | 400/401/403/404/429/503 |
| Deployment | repeatable runtime | WSGI/settings | Docker/Gunicorn/Render |

---

## 32. Glossary

- **API:** قرارداد قابل‌فراخوانی بین Frontend و Backend.
- **Endpoint:** method+URL مشخص.
- **Tenant:** فروشگاه مالک داده.
- **IDOR:** دسترسی به object دیگری با تغییر ID.
- **JWT:** token امضاشدهٔ claimها.
- **Claim:** دادهٔ payload مثل user_id/exp.
- **Hash:** تبدیل یک‌طرفه؛ password/token خام را نگه نمی‌داریم.
- **Salt:** تصادفی‌سازی password hash.
- **Serializer:** parser/validator/renderer داده.
- **ORM:** ترجمهٔ object query به SQL.
- **QuerySet:** query lazy و chainable.
- **N+1:** یک query parent + query جدا برای هر child.
- **FK:** کلید خارجی.
- **M2M:** رابطهٔ چندبه‌چند با join table.
- **Constraint:** قانون enforce‌شده در DB.
- **Index:** ساختار سرعت lookup با هزینهٔ write/storage.
- **Migration:** تاریخچهٔ تغییر schema/data.
- **Atomic:** همه یا هیچ.
- **Rollback:** برگرداندن transaction ناموفق.
- **Row Lock:** جلوگیری از mutation هم‌زمان row.
- **Race Condition:** نتیجه وابسته به timing هم‌زمانی.
- **Snapshot:** مقدار تاریخی کپی‌شده؛ SaleItem prices/cost.
- **Ledger/Audit Trail:** ردیف‌های رخداد موجودی/تقاضا.
- **Pagination:** تقسیم list به page.
- **CORS:** اجازهٔ browser به origin دیگر.
- **CSRF:** جعل request در auth مبتنی بر cookie.
- **Throttle:** محدودیت نرخ تقریبی در DRF.
- **Liveness/Readiness:** زنده بودن process / آماده بودن dependency.
- **WSGI/ASGI:** interface server با Django؛ فعلی WSGI است.

---

## 33. Learning Roadmap

### Stage 1 — نقشه و request ساده

- Chapters: 1–8؛ files: config، users API.
- Trace: `/health/ready/`, `/users/me/`.
- باید بتوانی URL→View→response و 401/403 را توضیح دهی.

### Stage 2 — Data و ORM

- Chapters: 9–13؛ files: همهٔ models/migrations، catalog/customer views.
- Exercises: shell relations، lazy evaluation، SQL query.
- باید on_delete، unique و select/prefetch را توضیح دهی.

### Stage 3 — Security

- Chapters: 14–18، 25؛ files: settings، users/stores permissions/services.
- Trace: login/refresh، invite، cross-store 404.
- باید auth/authorization/tenant isolation را جدا کنی.

### Stage 4 — State و concurrency

- Chapters: 19–23؛ files: inventory/sales/wanted services و concurrency tests.
- Trace: batch و checkout.
- باید lock order و rollback را روی کاغذ توضیح دهی.

### Stage 5 — Production thinking

- Chapters: 24–30؛ files: Docker/Render/settings/middleware/frontend API.
- Exercise: یک 500 فرضی را با request ID debug کن و `EXPLAIN` یک report را بخوان.

### Stage 6 — Mastery

- Chapters: 31–36، همهٔ tests.
- یک feature را بدون نگاه به handbook end-to-end ارائه بده؛ سپس با code compare کن.

---

## 34. Check Your Understanding و Answer Key

### پرسش‌ها

10. اگر `current_stock` را با `.update()` در View تغییر دهیم چه invariantهایی می‌شکنند؟
11. اگر access expire ولی refresh معتبر باشد، دقیقاً چه sequence رخ می‌دهد؟
12. اگر field جدید required به Customer اضافه شود، چه لایه‌هایی باید تغییر کنند؟
13. چرا complete sale ابتدا quantity خطوط variant یکسان را aggregate می‌کند؟
14. چرا manager بدون MembershipPermission rows هم مجاز است؟
15. حذف `prefetch_related('items__variant__product')` چه اثری دارد؟
16. چرا invalid cross-store object گاهی 404 و cross-store relation input گاهی 400 است؟
17. `transaction.atomic` بدون `select_for_update` همیشه race را حل می‌کند؟
18. چرا SaleItem `unit_price` و `unit_cost` snapshot دارد؟
19. چرا liveness نباید DB query بزند ولی readiness باید بزند؟

### Answer Key

1. client قابل‌دستکاری است؛ API مستقیماً قابل‌فراخوانی است. 2. ID global authorization نیست و existence leak می‌دهد. 3. balance read سریع و ledger trace/rebuild می‌دهد. 4. serializer UX/security ورودی و service دفاع برای caller/race است. 5. lock Sale. 6. خیر. 7. corruption چندmembership را آشکار می‌کند. 8. هنگام evaluation/serialization. 9. items رابطهٔ many است و join parent rows را تکثیر می‌کند؛ prefetch لازم است. 10. ledger، stock direction، nonnegative و atomicity. 11. 401→single refresh promise→rotate/store→retry once؛ failure clear/logout event. 12. model، migration/backfill، serializer/API type/frontend form/tests/docs؛ بسته به rule service/report. 13. دو line جدا نباید هرکدام موجودی یکسان را مستقل کافی تصور کنند. 14. policy code manager را implicit full-access تعریف کرده است. 15. N+1 شدید. 16. object lookup existence را پنهان می‌کند؛ invalid relation serializer به‌طور طبیعی field validation است. 17. خیر؛ atomic فقط boundary است، read-modify-write هنوز lock/F/constraint می‌خواهد. 18. تغییر قیمت آینده نباید تاریخ فروش/سود گذشته را تغییر دهد. 19. orchestrator باید process alive را مستقل و dependency readiness را جدا بداند.

---

## 35. Practical Exercises

1. `/users/me/` را از URL تا SQL trace کن.
2. در shell همهٔ Variantهای Store و net movement آن‌ها را مقایسه کن.
3. یک test بنویس که bug `SUM(DISTINCT quantity)` را نشان دهد؛ هنوز fix نکن تا red test را بفهمی.
4. با APIClient ثابت کن seller بدون capability 403 و با assignment 200 می‌گیرد.
5. یک serializer validation تمرینی برای price منفی طراحی کن و بگو چرا DB constraint هم لازم است.
6. یک migration فرضی nullable field، سپس required backfill را روی کاغذ طراحی کن.
7. query Sale list را با/بدون prefetch و `CaptureQueriesContext` مقایسه کن.
8. دو thread checkout را از tests قدم‌به‌قدم annotate کن.
9. یک invalid invite و expired invite را بفرست و تفاوت code/status را شرح بده.
10. یک feature کوچک آزمایشی فقط روی branch جدا طراحی کن: endpoint read-only movement summary؛ route/permission/serializer/query/test را مشخص کن.
11. 401 مصنوعی در frontend test بساز و refresh coalescing را مشاهده کن.
12. `manage.py spectacular --validate` را اجرا و contract routeها را با table این کتاب compare کن.

---

## 36. Final Mental Model

یک صفحهٔ نهایی:

```mermaid
flowchart TD
    A["Frontend request: feature API"] --> B["config/urls.py + app api/urls.py"]
    B --> C["Middleware: security, request ID, CORS..."]
    C --> D["JWTAuthentication -> request.user"]
    D --> E["IsAuthenticated + HasPermission/CanManageMembers"]
    E --> F["View/APIView: HTTP + tenant lookup"]
    F --> G["Serializer: shape + scoped relations"]
    G --> H["Service: business invariant + atomic + locks"]
    H --> I["ORM QuerySet/FK/aggregate"]
    I --> J[("PostgreSQL constraints + rows")]
    J --> K["Serializer/Response JSON + status"]
    K --> L["apiRequest: retry/error"]
    L --> M["TanStack Query/UI"]
```

- URL layer: `config/urls.py`, `<app>/api/urls.py`.
- Auth config: `config/settings/base.py`; login/password: `users`.
- Authorization/tenant: `stores.permissions` و `stores.services.get_current_membership` + scoped querysets.
- Contract: `<app>/api/serializers.py`.
- HTTP orchestration: `<app>/api/views.py`.
- Mutation rules: `<app>/services.py`، خصوصاً sales/inventory/stores/users/wanted.
- Persistence: models + migrations + PostgreSQL.
- Evidence: `tests/`؛ current code و passing tests از Handoff قدیمی معتبرترند.

اگر فقط یک اصل حفظ کنی: **هر request تجاری باید هویت را ثابت کند، Store را resolve کند، capability را کنترل کند، relationها را scope کند، داده را validate کند، state حساس را در service atomic تغییر دهد و اجازه دهد PostgreSQL constraint آخرین خط دفاع باشد.** این دقیقاً ستون فقرات Backend فعلی است.

