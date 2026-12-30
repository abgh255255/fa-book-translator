# پروتکل اجرایی ترجمه و انتشار بلندمدت کتاب

## ۱. راه‌اندازی دفتر پروژه
برای هر کتاب یک پوشه پروژه با `scripts/project_manager.py init <dir> --title "..." --profile <general|academic|ai|biomedical>` بساز. فایل‌های پیگیری پایدار:
- `project.json`: عنوان، پروفایل حوزه، قطع صفحه، تنظیمات پاورقی و وضعیت نسخه‌های خروجی.
- `source-map.csv`: فصل، زیربخش، صفحه PDF، صفحه چاپی، نوع عنصر و وضعیت استخراج.
- `progress.csv`: شناسه واحد، محدوده مبدأ، وضعیت (`extracted` → `translated` → `edited` → `source_checked` → `reviewed` → `merged` / `blocked`).
- `term-ledger.csv` و `name-ledger.csv`: دفتر سراسری اصطلاحات و نام‌ها و وضعیت پاورقی نخستین کاربرد در کل کتاب.
- `figure-ledger.csv` و `table-ledger.csv`: ثبت وضعیت استخراج، ترجمه، بازترسیم و مقابله تمام عناصر بصری.
- `issues.csv`: ابهام‌ها، OCR ناخوانا، خطاهای چاپی منبع و تصمیم‌های باز.
- `translation-memory.jsonl` و `alignment.jsonl`: حافظه ترجمه تأییدشده و هم‌ترازی شناسه‌دار مبدأ/مقصد.
- `book_rules.json` (اختیاری، بر پایه `resources/book_rules.example.json`): فهرست سیاه و هشدارهای اختصاصی همین کتاب.

## ۲. اندازه واحد و استخراج یکدست
- واحد ترجمه را بر اساس زیربخش و انسجام معنایی انتخاب کن (معمولاً ۵۰۰ تا ۱۲۰۰ واژه مبدأ) تا جدول‌ها و استدلال پیوسته شکسته نشوند.
- فایل‌های استخراج میانی فصل‌ها و زیرعامل‌ها باید مطابق `templates/chapter-blocks.schema.json` کلیدهای `k/page/t` و **شماره صفحه چاپی** یکدست داشته باشند.

## ۳. چرخه ترجمه سه‌مرحله‌ای هر واحد
1. کل واحد را یک بار برای فهم ساختار استدلال بخوان.
2. اصطلاحات، نام‌ها، ضمایر و ارجاعات را با `term-ledger.csv` و `name-ledger.csv` تطبیق بده؛ پاورقی انگلیسی فقط در نخستین کاربرد کل کتاب ثبت شود.
3. **گذر ۱ (`translated`):** ترجمه معنایی دقیق پاراگراف‌به‌پاراگراف بدون حذف یا خلاصه‌سازی.
4. **گذر ۲ (`edited`):** ویرایش مستقل فارسی مطابق `references/human-persian-editing.md` و `examples/before_after_samples.md`.
5. **گذر ۳ (`source_checked`):** مقابله کامل با متن اصلی (اعداد، نفی‌ها، قیود، ارجاعات، جدول‌ها، شکل‌ها).
6. اعتبارسنجی خودکار با `scripts/validate_translation.py` (با `--glossary`، `--profile` و `--rules`).
7. ذخیره واحد تأییدشده در `translation-memory.jsonl`، `alignment.jsonl` و `progress.csv`؛ ساخت و ذخیره خروجی فصل.

## ۴. تولید و ادغام نسخه‌های نهایی
بسته به درخواست کاربر، یک یا چند خروجی زیر تولید و راستی‌آزمایی شوند:
1. **نسخه Word یکپارچه (.docx):**
   - ساخت فصل‌ها با `build_book_docx.py` → تجمیع کل کتاب با `merge_book_docx.py` (بازشماره‌گذاری سراسری پاورقی‌ها `۱..N` و بررسی تکراری/بی‌ارجاع) → ممیزی فنی با `audit_docx.py`.
2. **نسخه مکتوب دیجیتال (EPUB3 + PDF راست‌به‌چپ):**
   - در صورت تولید متن در قالب `book-input.json`، تبدیل مستقیم به فصل‌های مارک‌داون با `book_json_to_md.py`.
   - کامپایل هم‌زمان EPUB3 و PDF با `build_epub.py` (یا PDF مستقل با `build_pdf.py`) و بازبینی تصویری صفحات کلیدی با `pymupdf`.
3. **نسخه صوتی ElevenLabs Reader (Audiobook EPUB3):**
   - پیش‌پردازش با `generate_tts_edition.py` → بازنویسی انسانی تمام نشانگرهای `[[TODO:TTS ...]]` طبق `references/tts-optimization-guide.md` → اعتبارسنجی با `validate_translation.py --tts` → کامپایل با `build_audiobook_epub.py`.

## ۵. توقف، ادامه و نمایه پایانی
- در شروع هر نشست جدید، ابتدا `project.json`، `progress.csv`، `term-ledger.csv` و `name-ledger.csv` را بخوان و از آخرین واحد تأییدنشده ادامه بده.
- واحدهای `reviewed` یا `merged` را دوباره ترجمه یا پاورقی‌گذاری نکن.
- نمایه الفبایی پایانی کتاب (Index) را تا نهایی شدن صفحه‌بندی فارسی در حالت `pending` نگه دار.
