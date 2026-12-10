# 🦊 فرش‌بان تصمیم‌یار (MVP)

لایهٔ مکملِ فقط‌خواندنی روی بوریا + انبار: قول تحویل قابل دفاع + گردش تأیید + Audit.
تم الهام‌گرفته از foxhole-vpn (تیره/نارنجی/RTL فارسی). همهٔ داده‌ها و اعداد دمو
برچسب «نمونه نمایشی» دارند.

## شروع سریع

    python -m venv .venv
    # Windows (PowerShell):
    .\.venv\Scripts\Activate.ps1
    # Linux/macOS:
    source .venv/bin/activate

    pip install -r requirements.lock.txt
    pip install -e ".[dev]"

    farshban          # http://127.0.0.1:8000
    # یا: python -m farshban
    # یا: uvicorn farshban.main:app --reload

## دمو آفلاین

هیچ فراخوانی شبکه‌ای در زمان اجرا لازم نیست:

- HTMX در `farshban/static/vendor/htmx.min.js` قرار دارد (بارگذاری محلی).
- CSS فقط از فونت‌های سیستمی استفاده می‌کند؛ هیچ `@import` یا CDN بیرونی نیست.
- دادهٔ دمو از `seed/*.json` محلی خوانده می‌شود و در `farshban.db` ذخیره می‌گردد.
- اتصال واقعی به بوریا/انبار در این نسخه غیرفعال است (`LIVE_ENABLED=false`).

برای اجرا بدون اینترنت کافی است وابستگی‌ها یک‌بار نصب شوند و سپس:

    farshban

## نقش‌ها

`sales` · `industrial` · `commercial` · `manager` (از query `role` یا سوییچ نقش در topbar).
RBAC واقعی فاز بعد است؛ این نقش‌ها فقط دموی گردش تأیید را نشان می‌دهند.

## سناریوی پنج‌دقیقه‌ای (UC-08)

1. **فروش:** «سفارش جدید» → ثبت سفارش نمونه (سرمه‌ای/کرم) → صفحهٔ جزئیات.
2. **صنعتی:** میز فرمان → کسری مواد، pipeline و گلوگاه.
3. **سناریوها:** کارت‌های A/B/C با توضیح فارسی و فرضیات؛ B/C فقط اگر مجاز باشند.
4. **آزمایشگاه سناریو (`/lab`):** ویزارد شش‌گامی موجودی/فرمول/ظرفیت → برگهٔ محاسبهٔ شفاف →
   سناریو → تأیید/ارجاع. در نقش بازرگانی تأمین «حدودی (بازه)» یا «دقیق (تک‌تاریخ)» ثبت می‌شود؛
   موعد حدودی به‌صورت `promised_min..promised_max` نمایش داده می‌شود.
5. **صنعتی:** ارجاع به بازرگانی → **بازرگانی:** ثبت lead/ETA → محاسبهٔ مجدد → بازگشت به صنعتی.
6. **مدیر/صنعتی:** تأیید سناریو → ثبت در Audit و امکان بازگردانی.
7. صفحهٔ Audit: چه کسی، چه زمانی، چرا و با چه داده‌ای موعد را تغییر داد.

## تست و کیفیت

    pytest -q
    ruff check .

## ساختار

    farshban/   app, connectors, engine, routers, templates, static
    seed/       دادهٔ دمو: order, requirement, material, capacity, supply
    tests/      engine, scenarios, connectors, routes, jalali

اسناد: `AGENTS.md` `architecture.md` `design_guideline.md` `pr_strategy.md`
`prd.md` `use_case.md`

## Definition of Done

- [x] UI فارسی و RTL با تم Foxhole و فقط توکن‌های طراحی.
- [x] badge «نمونه نمایشی» روی داده‌ها و اعداد دمو.
- [x] موعد پیشنهادی تا تأیید انسانی «تعهد» نیست؛ تأیید + AuditLog دارد.
- [x] همهٔ snapshotها `source_system` + `imported_at` + `validation_status` دارند.
- [x] LiveMode فقط stub با گیت مجوز است؛ هیچ نوشتنی روی منبع واقعی نیست.
- [x] حالت‌های empty / loading / error برای صفحه‌ها و پنل همگام‌سازی.
- [x] `pytest -q` و `ruff check .` سبز.
- [x] دمو آفلاین با HTMX محلی و بدون CDN بالا می‌آید.
