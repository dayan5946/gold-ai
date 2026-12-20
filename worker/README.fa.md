# راه‌اندازی اتصال امن بک‌تست GOLD AI

این Worker فقط شروع بک‌تست موجود در GitHub Actions را درخواست می‌کند. توکن GitHub هرگز وارد سایت عمومی نمی‌شود.

## ۱) ساخت Worker در Cloudflare (با گوشی هم امکان‌پذیر است)
1. وارد داشبورد Cloudflare شو: https://dash.cloudflare.com/
2. از بخش **Workers & Pages** گزینه **Create** و سپس **Create Worker** را بزن.
3. نامی مثل `gold-ai-backtest-trigger` انتخاب کن و Worker را بساز.
4. در ویرایشگر کد، محتوای فایل `worker/backtest-trigger.js` را کامل جایگزین کد پیش‌فرض کن و Deploy را بزن.

## ۲) افزودن متغیرها و Secretها
در صفحه Worker به **Settings → Variables and Secrets** برو و این سه مورد را اضافه کن:
- **Secret** با نام `GITHUB_TOKEN`: یک Fine-grained Personal Access Token از GitHub که فقط به مخزن `dayan5946/gold-ai` دسترسی دارد و مجوز **Actions: Read and write** دارد.
- **Secret** با نام `GOLD_AI_ACCESS_KEY`: یک رمز تصادفی و طولانی که خودت می‌سازی. همین رمز را بعداً فقط در کادر «کلید دسترسی Worker» داخل GOLD AI وارد می‌کنی.
- **Text variable** با نام `ALLOWED_ORIGIN` و مقدار `https://dayan5946.github.io`.

پس از ذخیره متغیرها، Worker را دوباره Deploy کن. اگر دامنه Pages تو متفاوت است، مقدار ALLOWED_ORIGIN باید فقط با مبدأ واقعی سایتت یکی باشد (بدون مسیر انتهایی).

## ۳) استفاده داخل GOLD AI
1. آدرس Worker را از صفحه Worker کپی کن (شکل آن شبیه `https://gold-ai-backtest-trigger.<حساب>.workers.dev` است).
2. داشبورد GOLD AI را باز کن و در بخش «کارنامه واقعی استراتژی» آدرس Worker و رمز مرحله قبل را وارد کن.
3. «شروع بک‌تست ۱۸۰ روزه» را بزن. وضعیت اجرا در همان صفحه پیگیری می‌شود و پس از موفقیت، گزارش تازه بارگذاری خواهد شد.

## امنیت
- هرگز مقدار `GITHUB_TOKEN` را در فایل‌های مخزن، پیام چت یا کد صفحه قرار نده.
- رمز `GOLD_AI_ACCESS_KEY` را هم در مخزن منتشر نکن و برای هیچ‌کس ارسال نکن.
- این بک‌تست با داده‌های تاریخی Dukascopy انجام می‌شود؛ قیمت و هزینه‌های اجرای واقعی IC Markets ممکن است متفاوت باشد.
