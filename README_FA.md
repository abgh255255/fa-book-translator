# مهارت جامع ترجمه، ویرایش و انتشار کتاب انگلیسی به فارسی (`fa-book-translator` نسخه ۴٫۱)

این بسته برای Agentهای سازگار با استاندارد **Agent Skills** (شامل Antigravity، OpenCode، Claude Code، Codex و **Gemini Web**) طراحی شده است. نسخه ۴ تمام قابلیت‌های مدیریت پروژه بلندمدت، ویرایش انسانی سه‌مرحله‌ای، پاورقی واقعی Word، بازترسیم نمودارها و ممیزی فنی DOCX را با استانداردهای نگارشی چندحوزه‌ای، سیستم اصطلاح‌شناسی سه‌رده‌ای و خط لوله انتشار هم‌زمان **Word + EPUB3 + PDF راست‌به‌چپ + کتاب صوتی ElevenLabs Reader (TTS)** ترکیب می‌کند.

---

## قابلیت‌های کلیدی نسخه ۴
- **پوشش چندحوزه‌ای هوشمند:** علوم تربیتی و سنجش، متون دانشگاهی، هوش مصنوعی/یادگیری ماشین/مهندسی و زیست‌پزشکی — با سیستم **اصطلاح‌شناسی سه‌رده‌ای** (فارسی طبیعی، نویسه‌گردانی مصوب صنعت، فهرست سیاه) و اولویت مطلق واژه‌نامه اختصاصی هر پروژه (`project/term-ledger.csv` و `book_rules.json`).
- **ویرایش انسانی سه‌مرحله‌ای و ذائقه نثر فارسی:** گذرهای `translated` → `edited` → `source_checked` همراه با قوانین پرهیز از گرته‌برداری (Anti-Calquing)، حذف افعال سنگین (`می‌گشتند`/`می‌گردند`)، شکستن زنجیره‌های `؛ یعنی ...` و نمونه‌های عینی قبل/بعد.
- **پاورقی واقعی Word یک‌بار در کل کتاب:** ثبت سراسری اصطلاحات و نام‌ها در کل پروژه، تجمیع فصل‌ها با بازشماره‌گذاری `۱..N` (`merge_book_docx.py`) و ممیزی فنی XML/ZIP (`audit_docx.py`).
- **بازترسیم نمودارها و جدول‌های واقعی:** رندر چندسکویی SVG+PNG با استانداردهای بصری انتشاراتی (متن مشکی، پس‌زمینه مینیمال، عدم همپوشانی، پالت معنادار) از طریق Chrome/Edge headless یا Pillow+libraqm.
- **انتشار هم‌زمان در ۴ فرمت:**
  1. **Word (.docx)** قابل ویرایش با قطع‌های `raqei`، `roghi`، `vaziri`، `a4`، `a5`، `b5`، `6x9`، `letter`.
  2. **EPUB3** راست‌به‌چپ با فونت تعبیه‌شده Vazirmatn، عایق‌سازی BiDi و فرمول‌های MathML.
  3. **PDF راست‌به‌چپ انتشاراتی** چندموتوره (`chromium` → `weasyprint` → `reportlab` → `html`) با فهرست مطالب شماره‌صفحه‌دار فارسی، نشانک‌ها (Bookmarks) و `/Direction /R2L`.
  4. **کتاب صوتی ElevenLabs Reader (TTS EPUB3)** با پیش‌پردازش ایمن (`[[TODO:TTS ...]]`) و اعتبارسنجی صوتی.
- **پل یکپارچه JSON به Markdown:** اسکریپت `book_json_to_md.py` فایل `book-input.json` پروژه را مستقیم به فصل‌های Markdown تبدیل می‌کند تا از یک منبع واحد هم Word و هم EPUB3/PDF/Audiobook بسازید.
- **سازگاری کامل با Windows/macOS/Linux و سندباکس آفلاین Gemini Web:** پشتیبانی بومی از فونت‌ها و مرورگرهای ویندوز (Chrome/Edge) و موتورهای Pure-Python بدون نیاز به اینترنت یا Pandoc در Gemini Web.

---

## نصب در ابزارهای مختلف

### ۱. Antigravity (Windows)
پوشه `fa-book-translator` را در مسیر زیر کپی کنید:
`%USERPROFILE%\.gemini\config\skills\fa-book-translator\`

### ۲. OpenCode (Windows / Linux / macOS)
- ویندوز: `%USERPROFILE%\.config\opencode\skills\fa-book-translator\`
- لینوکس/مک: `~/.config/opencode/skills/fa-book-translator/`

### ۳. مسیر مشترک بین چند ابزار
`%USERPROFILE%\.agents\skills\fa-book-translator\`

### ۴. Gemini Web (`gemini.google.com`)
فایل `fa-book-translator-v4-gemini-web.zip` (که `SKILL.md` دقیقاً در ریشه آن قرار دارد) را از مسیر زیر بارگذاری کنید:
`Customize → Skills → Add skill → Upload`

---

## نصب وابستگی‌ها (محیط محلی)
در سندباکس آفلاین Gemini Web نیازی به نصب نیست؛ در محیط محلی برای تمام قابلیت‌ها:
```bash
python -m pip install -r requirements.txt
```

---

## فرمان‌های کاربردی و گردش‌کار سریع

### ۱. راه‌اندازی و پیگیری پروژه کتاب
```bash
python scripts/project_manager.py init ./my-book --title "عنوان کتاب" --profile ai
python scripts/project_manager.py add-progress ./my-book --unit-id CH01-S01 --chapter "فصل ۱" --status source_checked
python scripts/project_manager.py add-memory ./my-book --source "Source text" --translation "ترجمه تأییدشده" --context "CH01"
python scripts/project_manager.py report ./my-book
```

### ۲. اعتبارسنجی جامع (JSON، بلوک فصل یا Markdown و TTS)
```bash
# بررسی فایل ورودی Word همراه با واژه‌نامه پروژه
python scripts/validate_translation.py book-input.json --glossary my-book/term-ledger.csv

# بررسی جفت بلوک‌های فصل
python scripts/validate_translation.py --source-blocks ch01_src.json --translations ch01_tr.json --glossary my-book/term-ledger.csv

# بررسی پوشه فصل‌های Markdown با پروفایل هوش مصنوعی و قوانین اختصاصی کتاب
python scripts/validate_translation.py translated --profile ai --rules book_rules.json

# بررسی نسخه صوتی (TTS)
python scripts/validate_translation.py translated_tts --tts
```

### ۳. بازترسیم نمودارها (SVG + PNG 300 DPI)
```bash
python scripts/render_diagram.py figure-01.json --out my-book/figures/rendered/FIG-001
python scripts/render_diagram.py --html diagram-complex.html --width 1280 --height 600 --scale 2 --out my-book/figures/rendered/FIG-002
```

### ۴. تولید، تجمیع و ممیزی نسخه Word (.docx)
```bash
python scripts/build_book_docx.py book-input.json build/chapter-01.docx
python scripts/merge_book_docx.py manifest.json build/Complete-Book-FA.docx
python scripts/audit_docx.py build/Complete-Book-FA.docx
```

### ۵. تولید نسخه مکتوب دیجیتال (EPUB3 + RTL PDF)
```bash
# در صورت داشتن book-input.json، تبدیل به فصل‌های مارک‌داون:
python scripts/book_json_to_md.py book-input.json --out-dir translated --meta-out epub_config/metadata.yaml

# تولید هم‌زمان EPUB3 و PDF (مثلاً قطع وزیری)
python scripts/build_epub.py --input translated --output build/Book_Textbook.epub --page-size vaziri

# تولید مستقل فقط PDF (مثلاً قطع رقعی با موتور خودکار)
python scripts/build_pdf.py --input translated --output build/Book_Textbook.pdf --page-size raqei
```

### ۶. تولید نسخه صوتی ElevenLabs Reader (TTS)
```bash
python scripts/generate_tts_edition.py --input translated --output translated_tts
# پس از بازنویسی بلوک‌های [[TODO:TTS ...]] به فارسی گفتاری:
python scripts/validate_translation.py translated_tts --tts
python scripts/build_audiobook_epub.py --input translated_tts --output build/Book_Audiobook.epub
```

### ۷. اعتبارسنجی و بسته‌بندی خود مهارت (ZIP)
```bash
# بسته استاندارد برای Antigravity / OpenCode (پوشه fa-book-translator/ در ریشه)
python scripts/package_skill.py --layout folder --output fa-book-translator-v4.zip

# بسته ویژه آپلود در Gemini Web (SKILL.md مستقیم در ریشه)
python scripts/package_skill.py --layout root --output fa-book-translator-v4-gemini-web.zip
```
