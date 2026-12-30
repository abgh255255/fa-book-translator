# مهارت جامع ترجمه، ویرایش و انتشار کتاب انگلیسی به فارسی (`fa-book-translator`)

![Version](https://img.shields.io/badge/version-4.1.0-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Agent Skills](https://img.shields.io/badge/Agent%20Skills-Compatible-purple)
![Formats](https://img.shields.io/badge/Output-DOCX%20%7C%20EPUB3%20%7C%20RTL%20PDF%20%7C%20TTS-orange)

یک مهارت (Skill) کامل و آماده انتشار برای ایجنت‌های هوش مصنوعی سازگار با استاندارد **Agent Skills** (شامل **Antigravity**، **OpenCode**، **Claude Code**، **Codex** و **Gemini Web**).

این مهارت برای **ترجمه کامل و بلندمدت کتاب‌های انگلیسی به فارسی** طراحی شده است؛ از استخراج ساختاری PDF و مدیریت حافظه ترجمه و واژه‌نامه اختصاصی گرفته تا ویرایش انسانی سه‌مرحله‌ای، بازترسیم برداری شکل‌ها، پاورقی واقعی Word (یک‌بار در کل کتاب) و انتشار هم‌زمان در **چهار فرمت حرفه‌ای**:

1. **نسخه Word قابل ویرایش (`.docx`)** با پاورقی واقعی Word، فهرست مطالب میدانی، جدول‌های قابل ویرایش و ممیزی فنی XML.
2. **نسخه کتاب الکترونیک (`.epub` — EPUB3)** راست‌به‌چپ با فونت تعبیه‌شده `Vazirmatn`، عایق‌سازی دوجهته (BiDi) و فرمول‌های برداری MathML.
3. **نسخه PDF راست‌به‌چپ انتشاراتی (`.pdf`)** چندموتوره (Chromium / WeasyPrint / ReportLab / HTML) با فهرست مطالب دارای شماره‌صفحه واقعی فارسی، نشانک‌های سلسله‌مراتبی (Bookmarks) و `/Direction /R2L`.
4. **نسخه کتاب صوتی (Audiobook / TTS EPUB3)** بهینه‌شده برای اپلیکیشن **ElevenLabs Reader** با حذف تپق‌های پرانتزی و روایت شهودی فرمول‌ها و کدها.

---

## ویژگی‌های کلیدی نسخه ۴

- **مدیریت پروژه بلندمدت و قابل ازسرگیری:** ثبت خودکار پیشرفت فصل‌ها، نقشه صفحات چاپی/PDF، دفتر سراسری اصطلاحات (`term-ledger.csv`)، دفتر اسامی (`name-ledger.csv`)، حافظه ترجمه (`translation-memory.jsonl`) و هم‌ترازی پاراگراف‌به‌پاراگراف (`alignment.jsonl`).
- **ویرایش انسانی سه‌مرحله‌ای و واژه‌نامه بافت‌محور رفع ترجمه‌زدگی:** هیچ فصلی بدون تکمیل هر سه گذر `translated` (ترجمه معنایی) ← `edited` (ویرایش مستقل فارسی) ← `source_checked` (مقابله کامل با مبدأ) نهایی نمی‌شود؛ همراه با جدول بافت‌محور رفع عبارت‌های اداری و ترجمه‌زده (با ستون «نمونهٔ حفظ» برای جلوگیری از ویرایش ماشینی) و حفاظت در برابر دستورات درون متن (Prompt Injection Defense).
- **پرهیز از گرته‌برداری و ذائقه نثر فارسی:** جایگاه درست فعل، حذف افعال سنگین (`می‌گشتند`/`می‌گردند`)، شکستن زنجیره‌های `؛ یعنی ...`، کنترل صفات تبلیغاتی و نمونه‌های عینی قبل/بعد در `examples/before_after_samples.md`.
- **سیستم اصطلاح‌شناسی سه‌رده‌ای (3-Tier Terminology):** اولویت مطلق با واژه‌نامه پروژه (`project/term-ledger.csv` و `book_rules.json`) همراه با پروفایل‌های آماده برای حوزه‌های **علوم تربیتی/دانشگاهی** (`academic`)، **هوش مصنوعی و مهندسی** (`ai`) و **زیست‌پزشکی** (`biomedical`).
- **پاورقی انگلیسی واقعی یک‌بار در کل کتاب:** ثبت سراسری پاورقی‌ها در سطح کل کتاب، ادغام فصل‌ها با بازشماره‌گذاری یکپارچه `۱..N` (`merge_book_docx.py`) و ممیزی فنی پس از تولید (`audit_docx.py`).
- **بازترسیم برداری شکل‌ها و نمودارها (`render_diagram.py`):** رندر چندسکویی (Windows / macOS / Linux) به `SVG` + `PNG` با وضوح ۳۰۰ DPI و رعایت استانداردهای بصری (متن مشکی، پس‌زمینه سفید مینیمال، عدم همپوشانی و پالت معنادار).
- **پل یکپارچه `book-input.json` به Markdown (`book_json_to_md.py`):** از یک منبع ترجمه‌شده واحد، هم نسخه Word و هم EPUB3، PDF و کتاب صوتی تولید کنید.
- **سازگاری کامل با سندباکس آفلاین Gemini Web:** اجرای تمام اعتبارسنج‌ها و موتورهای جایگزین Pure-Python (EPUB3 و ReportLab با شکل‌دهی کامل فارسی و BiDi) بدون نیاز به اینترنت، Pandoc یا نصب بسته خارجی.

---

## روش‌های نصب

### روش ۱: نصب سریع با Git (توصیه‌شده)

**در Antigravity (ویندوز):**
```powershell
git clone https://github.com/abgh255255/fa-book-translator.git "$env:USERPROFILE\.gemini\config\skills\fa-book-translator"
```

**در OpenCode (ویندوز):**
```powershell
git clone https://github.com/abgh255255/fa-book-translator.git "$env:USERPROFILE\.config\opencode\skills\fa-book-translator"
```

**در OpenCode (لینوکس / macOS):**
```bash
git clone https://github.com/abgh255255/fa-book-translator.git ~/.config/opencode/skills/fa-book-translator
```

**مسیر مشترک بین ابزارهای سازگار با Agent Skills:**
```powershell
git clone https://github.com/abgh255255/fa-book-translator.git "$env:USERPROFILE\.agents\skills\fa-book-translator"
```

### روش ۲: نصب از طریق ابزار `skills`
```bash
npx skills add abgh255255/fa-book-translator
```

### روش ۳: استفاده در Gemini Web (`gemini.google.com`)
1. فایل `fa-book-translator-v4-gemini-web.zip` را از بخش [Releases](https://github.com/abgh255255/fa-book-translator/releases) دانلود کنید (یا با `python scripts/package_skill.py --layout root --output fa-book-translator-gemini-web.zip` بسازید).
2. در سایت `gemini.google.com` به مسیر زیر بروید و فایل ZIP را آپلود کنید:  
   **Customize → Skills → Add skill → Upload**

---

## نصب وابستگی‌های پایتون (برای اجرای محلی اسکریپت‌ها)

در سندباکس آفلاین Gemini Web نیازی به نصب بسته نیست. در سیستم شخصی برای فعال بودن تمام قابلیت‌های Word، PDF و نمودار:

```bash
python -m pip install -r requirements.txt
```

---

## گردش‌کار و نمونه دستورات پرکاربرد

### ۱. راه‌اندازی و پیگیری پروژه کتاب
```bash
python scripts/project_manager.py init ./my-book --title "عنوان کتاب" --profile ai --page-size vaziri
python scripts/project_manager.py add-progress ./my-book --unit-id CH01-S01 --chapter "فصل ۱" --status source_checked
python scripts/project_manager.py add-memory ./my-book --source "Source text" --translation "ترجمه تأییدشده" --context "CH01"
python scripts/project_manager.py report ./my-book
```

### ۲. اعتبارسنجی خودکار ترجمه (JSON، بلوک فصل، Markdown و TTS)
```bash
# بررسی فایل ورودی Word همراه با واژه‌نامه اختصاصی پروژه
python scripts/validate_translation.py book-input.json --glossary my-book/term-ledger.csv

# بررسی جفت بلوک‌های استخراج‌شده و ترجمه فصل
python scripts/validate_translation.py --source-blocks ch01_src.json --translations ch01_tr.json --glossary my-book/term-ledger.csv

# بررسی پوشه فصل‌های Markdown با پروفایل هوش مصنوعی و قوانین اختصاصی کتاب
python scripts/validate_translation.py translated --profile ai --rules book_rules.json

# بررسی نسخه صوتی ElevenLabs (TTS)
python scripts/validate_translation.py translated_tts --tts
```

### ۳. بازترسیم نمودارها و شکل‌های فارسی (SVG + PNG)
```bash
python scripts/render_diagram.py figure-01.json --out my-book/figures/rendered/FIG-001
python scripts/render_diagram.py --html diagram-complex.html --width 1280 --height 600 --scale 2 --out my-book/figures/rendered/FIG-002
```

### ۴. تولید، تجمیع و ممیزی نسخه Word (`.docx`)
```bash
python scripts/build_book_docx.py book-input.json build/chapter-01.docx
python scripts/merge_book_docx.py manifest.json build/Complete-Book-FA.docx
python scripts/audit_docx.py build/Complete-Book-FA.docx
```

### ۵. تولید هم‌زمان EPUB3 و PDF راست‌به‌چپ
```bash
# تبدیل اختیاری از book-input.json به فصل‌های Markdown و metadata.yaml
python scripts/book_json_to_md.py book-input.json --out-dir translated --meta-out epub_config/metadata.yaml

# ساخت هم‌زمان EPUB3 و PDF (با قطع‌های آماده: raqei, roghi, vaziri, a4, b5, 6x9, letter)
python scripts/build_epub.py --input translated --output build/Book_Textbook.epub --page-size vaziri

# ساخت مستقل فقط PDF با انتخاب خودکار بهترین موتور (chromium -> weasyprint -> reportlab -> html)
python scripts/build_pdf.py --input translated --output build/Book_Textbook.pdf --page-size raqei
```

### ۶. تولید نسخه کتاب صوتی برای ElevenLabs Reader
```bash
python scripts/generate_tts_edition.py --input translated --output translated_tts
# پس از بازنویسی انسانی بلوک‌های [[TODO:TTS ...]] به فارسی گفتاری:
python scripts/validate_translation.py translated_tts --tts
python scripts/build_audiobook_epub.py --input translated_tts --output build/Book_Audiobook.epub
```

### ۷. بسته‌بندی و بررسی استاندارد مهارت (ZIP)
```bash
# آرشیو با پوشه fa-book-translator/ در ریشه (برای Antigravity / OpenCode)
python scripts/package_skill.py --layout folder --output fa-book-translator-v4.zip

# آرشیو با SKILL.md در ریشه (برای آپلود مستقیم در Gemini Web)
python scripts/package_skill.py --layout root --output fa-book-translator-v4-gemini-web.zip
```

---

## ساختار پوشه‌ها و فایل‌ها

| مسیر | توضیح |
|---|---|
| `SKILL.md` | دستورالعمل اصلی و قواعد الزام‌آور مهارت |
| `references/` | راهنماهای تخصصی ویرایش فارسی، واژه‌نامه سه‌رده‌ای، فهرست سیاه حوزه‌ها، شکل‌ها و جدول‌ها، صفحه‌آرایی Word، انتشار EPUB3/PDF و بهینه‌سازی TTS |
| `examples/` | نمونه‌های عینی قبل و بعد ترجمه در حوزه‌های عمومی، علوم تربیتی، هوش مصنوعی، زیست‌پزشکی و نسخه صوتی |
| `resources/` | استایل‌شیت‌های RTL و چاپی (`custom-rtl.css`، `print-pdf.css`)، قالب متادیتای EPUB/Audiobook و نمونه `book_rules.example.json` |
| `templates/` | طرحواره‌های JSON استاندارد برای ورودی کتاب، بلوک‌های استخراج فصل و مشخصات نمودار |
| `scripts/` | ۱۳ اسکریپت کامل مدیریت پروژه، اعتبارسنجی، ساخت/ادغام/ممیزی Word، رندر نمودار، پل JSON-به-Markdown، ساخت EPUB3/PDF/TTS و بسته‌بندی مهارت |

---

## نمونه پرامپت شروع پروژه ترجمه کتاب

```text
از مهارت fa-book-translator استفاده کن.
پروژه را به‌صورت یک پروژه بلندمدت مدیریت کن.
هیچ فصلی را بدون تکمیل سه مرحله زیر نهایی نکن:
1. ترجمه دقیق علمی
2. ویرایش انسانی و روان‌سازی فارسی
3. مقابله کامل با متن اصلی
تمام شکل‌ها، نمودارها و جدول‌ها را شناسایی، ترجمه و بازسازی کن.
حافظه ترجمه، دفتر اصطلاحات، دفتر اسامی و وضعیت پاورقی‌ها در کل کتاب مشترک باشند و هیچ محتوایی حذف یا خلاصه نشود.
پس از پایان هر فصل، فایل Word همان فصل و دفتر پیشرفت پروژه را ذخیره کن و در پایان نسخه یکپارچه Word (و در صورت نیاز EPUB3، PDF و نسخه صوتی) تولید کن.
```

---

## مجوز انتشار
این پروژه تحت مجوز **MIT** منتشر شده است. برای جزئیات به فایل [LICENSE](LICENSE) مراجعه کنید.
