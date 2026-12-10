# Smart Expense & Budget Tracker

منصة لمتابعة المصاريف والميزانيات الشخصية: عمليات دخل ومصروف، سقف شهري لكل تصنيف، تنبيهات، ورسم بياني. الواجهة عربية (RTL).

## التشغيل

المتطلبات: Docker مع Compose، واتصال بالإنترنت (لتنزيل الصور، ولتحميل Tailwind و Chart.js في المتصفح).

```bash
cd expense-tracker
cp .env.example .env              # اختياري، لكن يُنصح بضبط SECRET_KEY
docker compose up --build         # أو: docker-compose up --build
```

| الخدمة | العنوان |
|---|---|
| الواجهة | http://localhost:8080 |
| توثيق Swagger التفاعلي | http://localhost:8000/docs |
| فحص الصحة | http://localhost:8000/health |

**الحساب التجريبي:** `demo@example.com` / `Demo@12345` (يُنشأ فقط إذا كانت قاعدة البيانات فارغة).

```bash
docker compose logs -f backend    # متابعة السجلات
docker compose down               # إيقاف مع الاحتفاظ بالبيانات
docker compose down -v            # إيقاف وحذف البيانات نهائياً
```

> تغيير `POSTGRES_PASSWORD` بعد أول تشغيل لا يغيّر كلمة المرور داخل الـ Volume الموجود.

## هيكل المشروع

```text
expense-tracker/
├── backend/
│   ├── main.py              # نقاط النهاية وقواعد العمل
│   ├── models.py            # جداول SQLAlchemy
│   ├── schemas.py           # التحقق بـ Pydantic
│   ├── database.py          # الاتصال والجلسات
│   ├── auth.py              # bcrypt و JWT
│   ├── seed.py              # التصنيفات الافتراضية والبيانات التجريبية
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   ├── Dockerfile
│   ├── .dockerignore
│   └── tests/test_api.py
├── frontend/
│   ├── index.html
│   ├── style.css
│   ├── app.js
│   ├── nginx.conf
│   └── Dockerfile
├── docker-compose.yml
├── .env.example
├── .gitignore
└── README.md
```

## المعمارية

```mermaid
flowchart LR
  B[المتصفح] -->|HTTP :8080| N[Nginx<br/>الواجهة]
  N -->|/api| A[FastAPI :8000]
  A -->|SQLAlchemy| P[(PostgreSQL)]
  P --- V[(Volume: postgres_data)]
```

1. **العرض:** HTML و Tailwind و JavaScript، يقدمها Nginx ويمرر `/api/*` إلى الخادم.
2. **المنطق:** FastAPI يتحقق من المدخلات ويطبق المصادقة وقواعد الميزانية.
3. **البيانات:** PostgreSQL على شبكة `internal` لا تصل إليها الواجهة، ومنفذه غير منشور على الجهاز.

### تدفق إضافة عملية

```mermaid
sequenceDiagram
  participant U as المتصفح
  participant A as FastAPI
  participant D as PostgreSQL
  U->>A: POST /transactions + Bearer token
  A->>A: التحقق من JWT والمدخلات
  A->>D: هل التصنيف ملك المستخدم؟
  D-->>A: نعم
  A->>D: INSERT
  A-->>U: 201 Created
  U->>A: GET /analytics/summary
  A->>D: تجميع مصاريف الشهر
  A-->>U: الإجماليات والتنبيهات
```

## مخطط العلاقات (ERD)

```mermaid
erDiagram
  USERS ||--o{ CATEGORIES : owns
  USERS ||--o{ TRANSACTIONS : records
  CATEGORIES ||--o{ TRANSACTIONS : classifies

  USERS {
    int id PK
    string name
    string email UK
    string hashed_password
    timestamptz created_at
  }
  CATEGORIES {
    int id PK
    int user_id FK
    string name
    string type "expense | income"
    decimal monthly_limit "nullable"
  }
  TRANSACTIONS {
    int id PK
    int user_id FK
    int category_id FK
    decimal amount "greater than 0"
    string note "nullable"
    date occurred_at
  }
```

المفتاح الأجنبي المركب `(category_id, user_id)` يمنع على مستوى قاعدة البيانات ربط عملية بتصنيف مستخدم آخر.

## قواعد العمل

- نوع العملية (دخل/مصروف) يأتي من تصنيفها، فلا يمكن أن يتعارضا.
- السقف الشهري اختياري، ولتصنيفات المصاريف فقط.
- التنبيه: `ok` حتى 80%، و `warning` فوق 80% وحتى 100%، و `exceeded` فوق 100%، و `no_limit` دون سقف.
- الصافي = دخل الشهر − مصاريف الشهر (لا يُرحّل رصيد الأشهر السابقة).
- لا يُحذف تصنيف مرتبط بعمليات ولا يتغير نوعه (409).
- المبالغ `NUMERIC(12,2)` وتُرسل في JSON كأرقام.

## توثيق الـ API

المسارات أدناه على الخادم مباشرة (المنفذ 8000)، ومن خلال الواجهة تُسبق بـ `/api`. كل المسارات عدا التسجيل والدخول و `/health` تتطلب `Authorization: Bearer <token>`.

| الطريقة | المسار | الوظيفة | النجاح |
|---|---|---|---|
| POST | `/auth/register` | `{name, email, password}` (8 أحرف على الأقل) | 201 |
| POST | `/auth/login` | `{email, password}` | 200 |
| GET | `/auth/me` | المستخدم الحالي | 200 |
| GET | `/categories?type=` | قائمة التصنيفات | 200 |
| POST | `/categories` | `{name, type, monthly_limit?}` | 201 |
| PUT | `/categories/{id}` | تعديل كامل | 200 |
| DELETE | `/categories/{id}` | حذف | 204 |
| GET | `/transactions` | `date_from, date_to, category_id, type, limit, offset` | 200 |
| GET | `/transactions/{id}` | عملية واحدة | 200 |
| POST | `/transactions` | `{category_id, amount, occurred_at, note?}` | 201 |
| PUT | `/transactions/{id}` | تعديل كامل | 200 |
| DELETE | `/transactions/{id}` | حذف | 204 |
| GET | `/analytics/summary?month=YYYY-MM` | ملخص الشهر (الافتراضي: الحالي) | 200 |
| GET | `/health` | فحص الخادم وقاعدة البيانات | 200 |

رموز الأخطاء: `401` غير مصرح، `404` غير موجود أو يخص مستخدماً آخر، `409` تعارض، `422` مدخلات غير صالحة.

```bash
TOKEN=$(curl -s http://localhost:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"demo@example.com","password":"Demo@12345"}' \
  | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')

curl -s http://localhost:8000/analytics/summary -H "Authorization: Bearer $TOKEN"
```

## الاختبارات

تحتاج إلى قاعدة PostgreSQL **مخصصة للاختبار** يحتوي اسمها على `test`، لأن الاختبارات تحذف جداولها.

```bash
docker run --rm -d --name pg-test -p 5433:5432 \
  -e POSTGRES_PASSWORD=test -e POSTGRES_DB=expense_test postgres:16-alpine
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
TEST_DATABASE_URL=postgresql+psycopg://postgres:test@localhost:5433/expense_test pytest
docker stop pg-test
```

## قبل النشر على الإنترنت

الإعداد الحالي للتطوير المحلي (المنافذ مربوطة بـ `127.0.0.1`). قبل النشر:

- ضع `SECRET_KEY` وكلمة مرور قوية، واضبط `SEED_DEMO=false` على قاعدة بيانات جديدة، واحذف تلميح الحساب التجريبي من `index.html`.
- فعّل HTTPS، وأضف تحديداً لمعدل محاولات الدخول (rate limiting).
- التوكن محفوظ في `localStorage`، و `HttpOnly cookie` أكثر أماناً.
- ابنِ Tailwind مسبقاً بدلاً من CDN.
- استخدم Alembic لترحيل الجداول (`create_all` لا يعدّل الجداول الموجودة).
- الميزانيات المشتركة بين عدة مستخدمين غير مدعومة حالياً.
## استخدام الذكاء الاصطناعي
كُتب كود هذا المشروع وتوثيقه بالاستعانة بمساعد الذكاء الاصطناعي Claude من Anthropic، بناءً على المواصفات المطلوبة. وقمت بتثبيت البيئة وتشغيل المشروع وتجربته ورفعه على GitHub.
