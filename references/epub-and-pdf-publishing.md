# راهنمای فنی انتشار دیجیتال: EPUB3 و PDF راست‌به‌چپ (محلی و Gemini Web)

این سند معماری انتشار نسخه مکتوب دیجیتال (Reading / Textbook Edition) در دو فرمت **EPUB3** و **PDF راست‌به‌چپ** را تشریح می‌کند که هر دو از یک منبع واحد (`translated/*.fa.md` یا خروجی `book_json_to_md.py`) و استایل‌شیت‌های مشترک `resources/custom-rtl.css` و `resources/print-pdf.css` تولید می‌شوند.

---

## ۱. تایپوگرافی، BiDi و MathML در EPUB3

### عایق‌سازی دوجهته (BiDi Isolation)
در متون فنی، علمی و زیست‌پزشکی، حضور اصطلاحات انگلیسی، شناسه‌های کد (`clip_grad_norm_`) و اختصارها (`PCR`، `LLM`) درون جملات فارسی بسیار رایج است. در `resources/custom-rtl.css` و `build_pdf.py`:
- ریشه سند با `direction: rtl` و فونت `Vazirmatn` تنظیم می‌شود.
- قطعات و پرانتزهای انگلیسی به‌طور خودکار با `<bdi dir="ltr">` و `unicode-bidi: isolate` عایق‌سازی می‌شوند تا علائم نگارشی و پرانتزها جابه‌جا نشوند.
- بلوک‌های کد (`pre, code`) با `direction: ltr; text-align: left` و فونت `DejaVuSansMono` رندر می‌شوند.

### تعبیه فونت و فرمول‌های ریاضی
- در حالت Pandoc (`build_epub.py`) فونت‌های `Vazirmatn` و `DejaVuSansMono` (از `--fonts` یا فونت‌های نصب‌شده سیستم در Windows/macOS/Linux) به‌طور خودکار کشف و با `--epub-embed-font` تعبیه می‌شوند و فرمول‌های LaTeX با `--math-method=mathml` به MathML برداری تبدیل می‌گردند.
- در نبود Pandoc (مانند سندباکس آفلاین Gemini Web)، اسکریپت خودکار به موتور **Pure-Python EPUB3** (`scripts/persian_fallback.py`) سوئیچ می‌کند و آرشیو استاندارد EPUB3 راست‌به‌چپ (`page-progression-direction="rtl"`, `nav.xhtml`, `toc.ncx`) می‌سازد.

---

## ۲. خط لوله چندموتوره PDF راست‌به‌چپ (`build_pdf.py`)

موتور پیش‌فرض (`--engine auto`) بهترین موتور موجود در محیط اجرا را برمی‌گزیند:

| اولویت | موتور (`--engine`) | محیط هدف | قابلیت‌ها |
| :---: | :--- | :--- | :--- |
| ۱ | `chromium` | محلی (Windows Chrome/Edge، Linux/macOS Chrome یا Playwright) | بالاترین کیفیت: HTML5 + MathML برداری + `@page` + رندر ۲گذره با PyMuPDF برای شماره‌صفحه واقعی فارسی در فهرست مطالب، نشانک‌های سلسله‌مراتبی (Bookmarks)، متادیتا و `/ViewerPreferences /Direction /R2L` |
| ۲ | `weasyprint` | محیط دارای WeasyPrint | رندر CSS Paged Media با HarfBuzz/Pango و `print-pdf.css` |
| ۳ | `reportlab` | **سندباکس آفلاین Gemini Web** یا سیستم بدون مرورگر | شکل‌دهی کامل حروف فارسی (اتصال حروف، نیم‌فاصله و لام‌الف) + شکست خط منطقی و چیدمان BiDi در `persian_fallback.py` بدون نیاز به `arabic_reshaper` یا `python-bidi` |
| ۴ | `html` | محیط فاقد کتابخانه PDF یا پیش‌نمایش مرورگر/Canvas | تولید HTML5 چاپی خودکفا (`@page` + تصاویر توکار) برای `Ctrl+P → Save as PDF` |

### قطع‌های آماده (`--page-size`)
- `a4` (`210mm × 297mm`) — پیش‌فرض در `build_pdf.py`
- `vaziri` (`170mm × 240mm`) — **قطع وزیری** استاندارد کتاب‌های علمی و مهندسی ایران
- `raqei` (`148mm × 210mm`) / `roghi` (`145mm × 215mm`) — **قطع رقعی**
- `b5` (`176mm × 250mm`) — کتاب‌های دانشگاهی بین‌المللی
- `6x9` (`6in × 9in`) — کتاب‌های فنی بین‌المللی
- `letter` (`8.5in × 11in`) — چاپ آمریکای شمالی
- یا هر ابعاد دلخواه CSS مانند `--page-size "165mm 235mm" --margins "20mm 18mm 20mm 18mm"`.

---

## ۳. فرمان‌های کلیدی

```bash
# پل تبدیل از book-input.json (پروژه Word) به فصل‌های مارک‌داون و متادیتا
python scripts/book_json_to_md.py book-input.json --out-dir translated --meta-out epub_config/metadata.yaml

# ساخت هم‌زمان EPUB3 و PDF راست‌به‌چپ (مثلاً قطع وزیری)
python scripts/build_epub.py --input translated --output build/Book_Textbook.epub --page-size vaziri

# ساخت فقط EPUB3 (بدون PDF)
python scripts/build_epub.py --input translated --output build/Book_Textbook.epub --no-pdf

# ساخت مستقل PDF با کنترل کامل
python scripts/build_pdf.py --input translated --output build/Book_Textbook.pdf \
  --metadata epub_config/metadata.yaml --page-size raqei --toc-depth 3
```

گزینه‌های پرکاربرد `build_pdf.py`:
- `--no-toc`، `--no-title-page`، `--no-running-header`، `--no-page-numbers`
- `--cover path/to/cover.png` و `--cover-fit contain|cover`
- `--chrome "C:\Program Files\Google\Chrome\Application\chrome.exe"` (در صورت تمایل به تعیین دستی مرورگر؛ در غیر این صورت Chrome/Edge ویندوز، مک و لینوکس خودکار کشف می‌شوند)
- `--keep-html debug.html` برای بررسی سریع HTML/CSS میانی

---

## ۴. چک‌لیست راستی‌آزمایی بصری (Visual QA)
پس از تولید PDF، صفحات نمونه (جلد، عنوان، فهرست مطالب، صفحه اول فصل، صفحه دارای فرمول/کد و جدول) را با `pymupdf` به PNG تبدیل و کنترل کن:
1. [ ] اتصال صحیح حروف فارسی و نبود مربع (tofu) به‌جای نیم‌فاصله.
2. [ ] نبود صفحه سفید ناخواسته بین جلد، عنوان، فهرست مطالب و فصل ۱.
3. [ ] تطابق دقیق شماره صفحات فارسی فهرست مطالب با پایین صفحات و لینک داخلی.
4. [ ] عایق‌سازی صحیح پرانتزها و کدهای انگلیسی بدون برهم‌ریختگی خط.
5. [ ] نبود سرریز افقی در بلوک‌های کد و جداول، و تکرار سرستون جداول چندصفحه‌ای.
6. [ ] وجود نشانک‌های سلسله‌مراتبی (`doc.get_toc()`) و جهت مطالعه راست‌به‌چپ (`/R2L`).
