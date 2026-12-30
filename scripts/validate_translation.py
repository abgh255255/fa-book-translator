#!/usr/bin/env python3
"""Unified QA validator for Persian book translations (v4, Python stdlib only).

Supports THREE input modes:
  1. Book-input JSON (chapters[].blocks[]):
       python validate_translation.py book-input.json [--glossary path] [--profile general|academic|ai|biomedical|all]
  2. Chapter source/translation JSON pair:
       python validate_translation.py --source-blocks src.json --translations tr.json [--glossary path]
  3. Markdown / text files or directories (Textbook or Audiobook TTS):
       python validate_translation.py translated/ [--profile ai] [--rules book_rules.json]
       python validate_translation.py translated_tts/ --tts [--rules book_rules.json]

Key checks:
  - Dynamic project glossary (--glossary .csv/.json/.md) & custom per-book rules (--rules book_rules.json)
  - Optional domain blacklist profiles (--profile ai / biomedical / all) without polluting unrelated books
  - Universal Persian typography & prose taste: Arabic ي/ك, tatweel ـ, ZWNJ (می‌/نمی‌/ها/های),
    space before punctuation, balanced parens/guillemets, archaic passives (می‌گشتند/می‌گردند),
    '؛ یعنی' run-ons, common calques, Western ASCII digits, unexpected Latin tokens
  - Audiobook/TTS mode (--tts or *.tts.md): flags [[TODO:TTS ...]], fenced code, display/inline math,
    pipe tables, images/links/URLs/HTML, parenthetical English duplicates, and long sentences (>35 words)
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from pathlib import Path

URL_DOI_RE = re.compile(r"(?:https?://\S+|www\.\S+|10\.\d{4,9}/\S+|ISBN[:\s-]*[\dXx-]+)", re.I)
INLINE_CODE_RE = re.compile(r"`[^`]+`")
INLINE_MATH_RE = re.compile(r"(?<!\\)\$[^$\n]+(?<!\\)\$")
MD_IMAGE_RE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]*\)")
HTML_TAG_RE = re.compile(r"</?[A-Za-z][A-Za-z0-9-]*(?:\s[^>]*)?/?>")
LATIN_PAREN_RE = re.compile(r"\(([A-Za-z][^()\n]*)\)")
TODO_TTS_RE = re.compile(r"\[\[TODO:TTS\b[^\]]*\]\]")
PERSIAN_CHAR_RE = re.compile(r"[آ-ی]")

DEFAULT_ALLOWED_LATIN = {
    "A", "B", "C", "D", "E", "F", "DOI", "ISBN", "URL", "PDF", "Word", "DOCX",
    "EPUB", "GCSE", "AQA", "PCR", "DNA", "RNA", "cDNA", "mRNA", "CCD",
    "AI", "ML", "LLM", "NLP", "AGI", "BPE", "RoPE", "MoE", "SFT", "LoRA", "GPU", "TPU", "API",
}

UNIVERSAL_ERRORS = {
    r"می[\u200c\s]+گشت(?:ند)?(?![آ-ی])": "از فعل طبیعی «می‌شد / می‌شدند» به جای «می‌گشت / می‌گشتند» استفاده کنید",
    r"می[\u200c\s]+گرد(?:د|ند)(?![آ-ی])": "از فعل طبیعی «می‌شود / می‌شوند» به جای «می‌گردد / می‌گردند» استفاده کنید",
    r"افزایش\s+بیشتری\s+نشان\s+نمی[\u200c\s]+دهد": "گرته‌برداری انگلیسی؛ از «دیگر افزایش نمی‌یابد» استفاده کنید",
    r"بازنمایی\s+گرافیکی": "از «نمایش» یا «تصویر» استفاده کنید",
    r"مفاهیم\s+حماسی": "گرته‌برداری epic concepts؛ از «مفاهیم بزرگ و پیچیده» استفاده کنید",
    r"لقمه[\u200c\s]*لقمه": "گرته‌برداری bite-sized؛ از «نکات جمع‌وجور و قابل‌هضم» استفاده کنید",
    r"ایجاز\s+و\s+فشردگی": "از «ایجاز و کوتاهی سخن» استفاده کنید",
}

UNIVERSAL_STYLE_WARNINGS = [
    (r"؛\s*یعنی(?![آ-ی])", "الگوی «؛ یعنی ...»؛ جمله را به دو جمله مستقل و شفاف بشکنید"),
    (r"(?<![آ-ی\u200c])متد(?:ها|های|ی)?(?![آ-ی])", "در نثر فارسی «روش» طبیعی‌تر از «متد» است (مگر نام متد برنامه‌نویسی)"),
    (r"می[\u200c\s]+باشد(?![آ-ی])", "فعل اداری «می‌باشد»؛ در نثر علمی روان «است» طبیعی‌تر است (مگر نقل‌قول حقوقی)"),
    (r"بدین[\u200c\s]*وسیله", "عبارت اداری «بدین‌وسیله»؛ در نبود بافت حقوقی/نقل‌قول حذف شود"),
    (r"(?:لازم|شایان)\s+به\s+ذکر\s+است", "مقدمه کلیشه‌ای «لازم/شایان به ذکر است»؛ در نبود تأکید صریح در مبدأ کوتاه شود"),
    (r"مبادرت\s+(?:ورزید|می[\u200c\s]*ورزد|فرمایید)", "فعل اداری سنگین «مبادرت ورزید»؛ با فعل ساده جایگزین شود"),
    (r"مورد\s+[آ-ی\u200c]+\s+قرار\s+(?:گرفت|گرفته|می[\u200c\s]*گیرد|می[\u200c\s]*گیرند|داد|داده|می[\u200c\s]*دهد)", "فعل کش‌دار «مورد ... قرار گرفت/داد»؛ در صورت امکان به فعل مستقیم تبدیل شود"),
    (r"از\s+[آ-ی\u200c]+(?:\s+[آ-ی\u200c]+)?\s+برخوردار\s+(?:است|هستند|بود)", "الگوی «از ... برخوردار است»؛ در نبود بافت حقوقی با «دارد» ساده‌تر می‌شود"),
    (r"در\s+نهایت\s+می[\u200c\s]*توان\s+گفت", "عبارت قالبی «در نهایت می‌توان گفت»؛ بررسی کنید که مطابق جمع‌بندی مبدأ باشد"),
]

AI_BLACKLIST = {
    r"گرادیان\s*کاهشی": "گرادیان دیسنت (Gradient Descent)",
    r"تابع\s*زیان": "تابع لاس (Loss Function)",
    r"محاسبه\s*زیان": "محاسبه لاس",
    r"کیسه\s*کلمات": "Bag of Words (بگ آو وردز)",
    r"کدگذاری\s*جفت\s*بایت": "BPE (بایت پیر انکودینگ)",
    r"امبدینگ\s*کلمات": "Word Embedding (ورد امبدینگ)",
    r"بیش[\u200c\s]*برازش": "اورفیتینگ (Overfitting)",
    r"کم[\u200c\s]*برازش": "آندرفیتینگ (Underfitting)",
    r"تانسور": "تِنسور (Tensor)",
    r"دسته‌بند(?!ه)": "کلاسیفایر (Classifier)",
    r"دسته\s*بند(?!ه)": "کلاسیفایر (Classifier)",
    r"بلاک\s*دیکودر": "دیکودر بلاک (Decoder Block)",
    r"خود[\u200c\s]*توجهی": "سلف‌اتنشن (Self-Attention)",
    r"اتنشن\s*چند\s*سر": "مولتی‌هد اتنشن (Multi-Head Attention)",
    r"اتنشن\s*چندسر": "مولتی‌هد اتنشن (Multi-Head Attention)",
    r"اتصال[\u200c\s]*مانده[\u200c\s]*ای": "رزیجوال کانکشن (Residual Connection)",
    r"اتصال[\u200c\s]*زنده[\u200c\s]*مانده": "رزیجوال کانکشن (Residual Connection)",
    r"امبدینگ\s*موقعیت\s*دورانی": "امبدینگ RoPE (امبدینگ زاویه‌ای)",
    r"پرسپترون\s*(?:چندلایه\s*)?موقعیت[\u200c\s]*محور": "Position-wise MLP",
    r"کش\s*کردن\s*کلید[\u200c\s]*مقدار": "کی‌وی کَشینگ (KV Caching)",
    r"ک[َه‌]*ش\s*کلید[\u200c\s]*مقدار": "کی‌وی کَش (KV Cache)",
    r"ترکیب\s*متخصصان": "Mixture of Experts / MoE",
    r"ادغام\s*مدل[\u200c\s]*ها": "مدل مرجینگ (Model Merging)",
    r"برش\s*گرادیان": "گرادیان کلیپینگ (Gradient Clipping)",
    r"بازشناسی\s*الگو": "تشخیص الگو (Pattern Recognition)",
    r"مرز\s*تصمیم[\u200c\s]*گیری": "دسیژن باندری (Decision Boundary)",
    r"درخت(?:[\u200c\s]*های)?\s*تصمیم": "دسیژن تری (Decision Trees)",
    r"هوش\s*مصنوعی\s*عمومی(?![آ-ی])": "AGI / هوش عمومی مصنوعی",
    r"زمستان[\u200c\s]*های\s*هوش\s*مصنوعی": "زمستان هوش مصنوعی (AI Winter)",
    r"هوش\s*مصنوعی\s*نمادین": "سیمبولیک ای‌آی (Symbolic AI)",
    r"هوش\s*مصنوعی\s*سنتی\s*خوش[\u200c\s]*ساخت": "GOFAI (Good Old-Fashioned AI)",
    r"مهندسی\s*(?:اعلان|یادآور)": "پرامپت انجینیرینگ (Prompt Engineering)",
    r"ژتون": "توکن (Token)",
    r"ترانسفورماتور": "ترنسفورمر (Transformer)",
    r"لوله‌کشی": "پایپ‌لاین (Pipeline)",
}

BIOMEDICAL_BLACKLIST = {
    r"واسرشت[\u200c\s]*(?:سازی|شده)": "دناتوراسیون / دناتوره شدن (Denaturation)",
    r"پی[\u200c\s]*سی[\u200c\s]*آر": "PCR (حفظ به خط انگلیسی)",
    r"دی[\u200c\s]*ان[\u200c\s]*ای": "DNA (حفظ به خط انگلیسی)",
    r"آر[\u200c\s]*ان[\u200c\s]*ای": "RNA (حفظ به خط انگلیسی)",
    r"نوردرن\s*بلات": "نورثرن بلات (با «ث»)",
    r"سادرن\s*بلات": "ساترن بلات",
    r"دامنه\s*پویایی": "دامنه دینامیک / گستره دینامیک (Dynamic Range)",
    r"نشر\s*(?:نور|فلورسانس)": "تابش / گسیل نور یا فلورسانس",
    r"چرخه\s*آستانه": "سایکل تِرِشْهولد (Ct)",
    r"خط\s*آستانه": "خط تِرِشْهولد (Threshold)",
    r"(?:فلوروفور|رنگ)\s*گزارشگر": "رنگ رِپورتِر (Reporter Dye)",
    r"منابع\s*برانگیختگی": "منابع نوری تحریک (Excitation)",
    r"دوربین[\u200c\s]*های\s*آرایه\s*جفت[\u200c\s]*شده\s*بار": "دوربین‌های CCD",
    r"شیمی[\u200c\s]*های\s*آشکارسازی": "روش‌های شیمیایی آشکارسازی",
}


def load_glossary(path: Path | None) -> dict[str, str]:
    if not path:
        return {}
    if not path.exists():
        raise FileNotFoundError(f"Glossary file not found: {path}")
    suf = path.suffix.lower()
    out: dict[str, str] = {}
    if suf == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                en = (row.get("term_en") or row.get("en") or "").strip()
                fa = (row.get("term_fa") or row.get("fa") or "").strip()
                if en and fa:
                    out[en] = fa
    elif suf == ".json":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict) and isinstance(data.get("entries"), list):
            for e in data["entries"]:
                if isinstance(e, dict) and e.get("en") and e.get("fa"):
                    out[str(e["en"]).strip()] = str(e["fa"]).strip()
        elif isinstance(data, dict):
            for k, v in data.items():
                if isinstance(v, str):
                    out[str(k).strip()] = v.strip()
        elif isinstance(data, list):
            for e in data:
                if isinstance(e, dict) and e.get("en") and e.get("fa"):
                    out[str(e["en"]).strip()] = str(e["fa"]).strip()
    elif suf in (".md", ".markdown"):
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line.startswith("|") or "---" in line:
                continue
            cols = [c.strip() for c in line.strip("|").split("|")]
            if len(cols) >= 2 and cols[0].lower() not in ("english term", "english", "term_en", "اصطلاح انگلیسی"):
                if cols[0] and cols[1]:
                    out[cols[0]] = cols[1]
    else:
        raise ValueError(f"Unsupported glossary format: {path.suffix} (use .csv, .json, or .md)")
    return out


def load_rules(path: Path | None, profile: str) -> dict:
    forbidden = dict(UNIVERSAL_ERRORS)
    warnings_map: dict[str, str] = {}
    tts_allow: set[str] = set()

    if profile in ("ai", "all"):
        forbidden.update(AI_BLACKLIST)
    if profile in ("biomedical", "all"):
        forbidden.update(BIOMEDICAL_BLACKLIST)

    if path:
        if not path.exists():
            raise FileNotFoundError(f"Rules file not found: {path}")
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        forbidden.update(data.get("forbidden", {}))
        warnings_map.update(data.get("warnings", {}))
        tts_allow.update(data.get("tts_allow_parens", []))

    return {"forbidden": forbidden, "warnings": warnings_map, "tts_allow_parens": tts_allow}


def strip_non_prose(text: str) -> str:
    cleaned = INLINE_CODE_RE.sub(" ", text)
    cleaned = INLINE_MATH_RE.sub(" ", cleaned)
    cleaned = MD_IMAGE_RE.sub(" ", cleaned)
    cleaned = MD_LINK_RE.sub(r"\1", cleaned)
    cleaned = URL_DOI_RE.sub(" ", cleaned)
    cleaned = HTML_TAG_RE.sub(" ", cleaned)
    return cleaned


def find_prose_ascii_digits(text: str) -> list[str]:
    if not PERSIAN_CHAR_RE.search(text):
        return []
    cleaned = strip_non_prose(text)
    cleaned = re.sub(r"^\s*[0-9]+\.\s+", "", cleaned)
    cleaned = re.sub(r"\b[A-Za-z]+[A-Za-z0-9._/-]*[0-9][A-Za-z0-9._/-]*\b", " ", cleaned)
    cleaned = re.sub(r"\b[0-9]+[A-Za-z][A-Za-z0-9._/-]*\b", " ", cleaned)
    cleaned = re.sub(r"\[\^\w+\]", " ", cleaned)
    return re.findall(r"(?<![0-9A-Za-z])[0-9]+(?:[.,][0-9]+)?(?![0-9A-Za-z])", cleaned)


def check_long_sentences(text: str, max_words: int = 35) -> list[int]:
    stripped = text.strip()
    if not stripped or stripped.startswith("#") or stripped.startswith(">"):
        return []
    out = []
    for s in re.split(r"[.!?؟]+", stripped):
        words = [w for w in s.strip().split() if PERSIAN_CHAR_RE.search(w) or w.isalnum()]
        if len(words) > max_words:
            out.append(len(words))
    return out


def check_persian_text(
    label: str,
    text: str,
    allowed_latin: set[str],
    rules: dict,
    errors: list[str],
    warnings: list[str],
    *,
    check_latin: bool = True,
    check_quotes: bool = True,
) -> None:
    prose = strip_non_prose(text)

    if "\u064a" in prose or "\u0643" in prose:
        errors.append(f"[{label}] Arabic yeh/kaf (ي/ك) detected; use Persian ی/ک.")
    if "\u0640" in prose:
        warnings.append(f"[{label}] Tatweel (ـ) detected; replace fake dashes (ــ) with em-dash (—).")
    if check_quotes and '"' in prose:
        warnings.append(f"[{label}] ASCII straight quote (\") detected; prefer Persian guillemets («»).")
    if re.search(r"(?<=\S)\s+[,،؛.:!?؟]", prose):
        warnings.append(f"[{label}] Space before punctuation detected (e.g. ' ،' or ' .').")

    for m in re.finditer(r"(?:^|[\s«(])(می|نمی)\s+([آابپتثجچحخدذرزژسشصضطظعغفقکگلمنوهی])", prose):
        warnings.append(f"[{label}] Missing ZWNJ after '{m.group(1)}': {m.group(0)!r}")
        break
    for m in re.finditer(r"(?<=[آ-ی])\s+(ها|های|هایی|هایم|هایت|هایش|هایمان|هایتان|هایشان)(?=[\s،؛.!?؟»)]|$)", prose):
        warnings.append(f"[{label}] Missing ZWNJ before plural suffix: {m.group(0)!r}")
        break

    if prose.count("(") != prose.count(")"):
        errors.append(f"[{label}] Unbalanced parentheses '('={prose.count('(')} vs ')'={prose.count(')')}.")
    if prose.count("«") != prose.count("»"):
        errors.append(f"[{label}] Unbalanced guillemets '«'={prose.count('«')} vs '»'={prose.count('»')}.")

    # Universal & domain/book forbidden rules
    for pattern, advice in rules["forbidden"].items():
        if re.search(pattern, prose):
            errors.append(f"[{label}] Forbidden/calque pattern '{pattern}' -> {advice}")

    # Universal & custom style warnings
    for pattern, msg in UNIVERSAL_STYLE_WARNINGS:
        if re.search(pattern, prose):
            warnings.append(f"[{label}] {msg}")
    for pattern, msg in rules["warnings"].items():
        if re.search(pattern, prose):
            warnings.append(f"[{label}] {msg}")

    # Western ASCII digits in Persian prose
    digits = find_prose_ascii_digits(text)
    if digits:
        warnings.append(f"[{label}] Western digit(s) in Persian prose: {digits[:6]}")

    # Unexpected Latin tokens (when enabled)
    if check_latin:
        lat_tokens = [tok for tok in re.findall(r"[A-Za-z]{2,}|[A-Za-z]", prose) if tok not in allowed_latin]
        if lat_tokens:
            warnings.append(f"[{label}] Latin token(s) in Persian text: {lat_tokens[:8]}")


def lint_markdown_files(
    files: list[Path],
    allowed_latin: set[str],
    rules: dict,
    force_tts: bool,
    check_latin: bool,
    errors: list[str],
    warnings: list[str],
) -> tuple[int, str]:
    whole_fa_parts: list[str] = []
    block_count = 0

    for fpath in files:
        is_tts = force_tts or fpath.name.endswith(".tts.md") or ".tts." in fpath.name or "tts" in fpath.parent.name.lower()
        lines = fpath.read_text(encoding="utf-8-sig").splitlines()
        in_code = False
        in_math = False

        for idx, line in enumerate(lines, 1):
            stripped = line.strip()
            label = f"{fpath.name}:L{idx}"

            if stripped.startswith("```"):
                in_code = not in_code
                if is_tts and in_code:
                    errors.append(f"[{label}] Fenced code block found in TTS file; rewrite into spoken prose.")
                continue
            if in_code:
                continue

            if stripped.startswith("$$"):
                single = len(stripped) > 2 and stripped.endswith("$$")
                opening = not in_math
                if is_tts and opening:
                    errors.append(f"[{label}] Display math block found in TTS file; rewrite into spoken prose.")
                if not single:
                    in_math = not in_math
                continue
            if in_math:
                continue

            if not stripped:
                continue

            block_count += 1
            if is_tts:
                if TODO_TTS_RE.search(line):
                    errors.append(f"[{label}] Unresolved TTS rewrite marker: {TODO_TTS_RE.search(line).group(0)}")
                if MD_IMAGE_RE.search(line):
                    errors.append(f"[{label}] Markdown image tag found in TTS file.")
                if MD_LINK_RE.search(line) or URL_DOI_RE.search(line):
                    errors.append(f"[{label}] Markdown link or URL found in TTS file.")
                if HTML_TAG_RE.search(line):
                    errors.append(f"[{label}] Raw HTML tag found in TTS file.")
                if INLINE_MATH_RE.search(line):
                    errors.append(f"[{label}] Inline LaTeX math found in TTS file: {INLINE_MATH_RE.search(line).group(0)}")
                if stripped.startswith("|") and stripped.count("|") >= 2:
                    errors.append(f"[{label}] Markdown table row found in TTS file; summarize in spoken prose.")
                for m in LATIN_PAREN_RE.finditer(line):
                    inner = m.group(1).strip()
                    if inner not in rules["tts_allow_parens"] and inner not in DEFAULT_ALLOWED_LATIN:
                        warnings.append(f"[{label}] Parenthetical Latin text in TTS file: '{m.group(0)}' (causes TTS stutter).")
                for wc in check_long_sentences(strip_non_prose(line)):
                    warnings.append(f"[{label}] Long sentence ({wc} words) for TTS pacing; split into shorter breath units.")

            check_persian_text(
                label,
                line,
                allowed_latin,
                rules,
                errors,
                warnings,
                check_latin=check_latin,
                check_quotes=False,  # Markdown headings/links/attributes often use straight quotes intentionally
            )
            whole_fa_parts.append(line)

    return block_count, "\n".join(whole_fa_parts)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", nargs="?", help="Book-input JSON file, Markdown/text file, or directory of Markdown chapters")
    ap.add_argument("--source-blocks", help="Chapter source blocks JSON (list of {k,page,t})")
    ap.add_argument("--translations", help="Chapter translations JSON (dict index->Persian text)")
    ap.add_argument("--glossary", help="Path to active project glossary (.csv, .json, or .md)")
    ap.add_argument("--rules", help="Path to per-book JSON rules (forbidden, warnings, tts_allow_parens)")
    ap.add_argument(
        "--profile",
        choices=["general", "academic", "ai", "biomedical", "all"],
        default="general",
        help="Domain blacklist profile (default: general)",
    )
    ap.add_argument("--tts", action="store_true", help="Enable Audiobook/TTS validation checks (auto-detected for *.tts.md)")
    ap.add_argument("--allow-latin", nargs="*", default=[], help="Additional allowed Latin tokens")
    ap.add_argument("--check-latin", action="store_true", help="Warn on non-allowlisted Latin tokens in Markdown mode too")
    ap.add_argument("--strict", action="store_true", help="Exit non-zero on warnings as well as errors")
    ap.add_argument("--json-report", help="Write structured JSON QA report to this path")
    args = ap.parse_args()

    allowed_latin = set(DEFAULT_ALLOWED_LATIN) | set(args.allow_latin)
    glossary = load_glossary(Path(args.glossary)) if args.glossary else {}
    rules = load_rules(Path(args.rules) if args.rules else None, args.profile)

    errors: list[str] = []
    warnings: list[str] = []
    items: list[tuple[str, str, str]] = []
    footnotes: list[dict] = []
    table_count = 0
    figure_count = 0
    chapter_count = 0
    block_count = 0
    whole_fa = ""

    if args.source_blocks and args.translations:
        src = json.loads(Path(args.source_blocks).read_text(encoding="utf-8-sig"))
        tr = json.loads(Path(args.translations).read_text(encoding="utf-8-sig"))
        chapter_count = 1
        if len(src) != len(tr):
            errors.append(f"Block count mismatch: source={len(src)} vs translations={len(tr)}")
        allowed_kinds = {"body", "bullet", "h2", "h3", "pull", "box_lead", "box_text", "table", "figure"}
        for i, b in enumerate(src):
            k = b.get("k") or b.get("kind")
            if k not in allowed_kinds:
                warnings.append(f"[block {i}] Non-standard kind {k!r} (expected one of {sorted(allowed_kinds)})")
            if "k" not in b or "t" not in b:
                warnings.append(f"[block {i}] Legacy keys {list(b.keys())}; standardize to k/page/t.")
            if k == "table":
                table_count += 1
            if k == "figure":
                figure_count += 1
            s_txt = b.get("t", b.get("text", ""))
            fa_txt = tr.get(str(i), "")
            if not fa_txt and s_txt.strip():
                errors.append(f"[block {i}] Missing Persian translation.")
            items.append((f"block {i}", s_txt, fa_txt))
    elif args.target:
        target_path = Path(args.target)
        if not target_path.exists():
            print(f"ERROR: Target path not found: {target_path}", file=sys.stderr)
            sys.exit(2)

        if target_path.is_dir() or target_path.suffix.lower() in (".md", ".markdown", ".txt"):
            md_files = (
                [target_path]
                if target_path.is_file()
                else sorted(p for p in target_path.iterdir() if p.is_file() and p.suffix.lower() in (".md", ".markdown", ".txt"))
            )
            if not md_files:
                print(f"ERROR: No markdown/text files found in {target_path}", file=sys.stderr)
                sys.exit(2)
            chapter_count = len(md_files)
            block_count, whole_fa = lint_markdown_files(
                md_files,
                allowed_latin,
                rules,
                force_tts=args.tts,
                check_latin=args.check_latin,
                errors=errors,
                warnings=warnings,
            )
        else:
            data = json.loads(target_path.read_text(encoding="utf-8-sig"))
            chapters = data.get("chapters", [])
            chapter_count = len(chapters)
            footnotes = data.get("footnotes", [])
            for ci, ch in enumerate(chapters):
                ch_title = ch.get("title", f"CH{ci+1}")
                for bi, b in enumerate(ch.get("blocks", [])):
                    typ = b.get("type", "paragraph")
                    if typ == "table":
                        table_count += 1
                        rows = b.get("rows", [])
                        if not rows:
                            errors.append(f"[{ch_title} B{bi}] Empty table.")
                        elif len({len(r) for r in rows}) > 1:
                            warnings.append(f"[{ch_title} B{bi}] Ragged table: row lengths differ.")
                    if typ in ("image", "figure"):
                        figure_count += 1
                        if not b.get("path"):
                            errors.append(f"[{ch_title} B{bi}] Figure/image missing path.")
                        elif not Path(b["path"]).exists():
                            errors.append(f"[{ch_title} B{bi}] Figure/image file not found: {b['path']}")
                    if typ in ("code", "math", "page_break"):
                        continue
                    items.append((f"{ch_title} B{bi}", b.get("source_text", ""), b.get("text", "")))
    else:
        ap.print_help()
        sys.exit(2)

    if items:
        block_count = len(items)
        whole_fa_parts = []
        for label, src_txt, fa_txt in items:
            if fa_txt:
                check_persian_text(label, fa_txt, allowed_latin, rules, errors, warnings, check_latin=True)
                whole_fa_parts.append(fa_txt)
            if src_txt and fa_txt and len(src_txt) >= 80:
                ratio = len(fa_txt) / max(len(src_txt), 1)
                if ratio < 0.55 or ratio > 1.65:
                    warnings.append(f"[{label}] Length ratio outlier fa/en={ratio:.2f} (en={len(src_txt)}, fa={len(fa_txt)}).")
        whole_fa = "\n".join(whole_fa_parts)

    # Footnote checks (when present in book-input JSON)
    anchors = []
    for i, fn in enumerate(footnotes, 1):
        a = fn.get("anchor", "")
        anchors.append(a)
        if whole_fa.count(a) < 1:
            errors.append(f"Footnote anchor #{i} not found in translated text: {a!r}")
    if len(anchors) != len(set(anchors)):
        errors.append("Duplicate footnote anchors detected.")

    # Dynamic glossary leakage & coverage check
    glossary_hits = 0
    if glossary:
        clean_whole = strip_non_prose(whole_fa)
        for en_term, fa_term in glossary.items():
            if len(en_term) >= 3 and en_term not in allowed_latin and re.search(r"(?i)\b" + re.escape(en_term) + r"\b", clean_whole):
                warnings.append(f"English glossary term remains in Persian text: {en_term!r} (expected {fa_term!r}).")
            if fa_term in whole_fa:
                glossary_hits += 1

    report = {
        "profile": args.profile,
        "tts_mode": args.tts,
        "chapters": chapter_count,
        "blocks": block_count,
        "tables": table_count,
        "figures": figure_count,
        "footnotes": len(footnotes),
        "glossary_terms_loaded": len(glossary),
        "glossary_terms_matched_fa": glossary_hits,
        "errors": errors,
        "warnings": warnings,
    }
    if args.json_report:
        Path(args.json_report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        f"Chapters: {chapter_count}; blocks/lines: {block_count}; tables: {table_count}; "
        f"figures: {figure_count}; footnotes: {len(footnotes)}; profile: {args.profile}; "
        f"glossary: {len(glossary)} ({glossary_hits} matched)"
    )
    for e in errors:
        print("ERROR:", e)
    for w in warnings:
        print("WARN:", w)
    if errors or (args.strict and warnings):
        sys.exit(1)
    print("QA checks passed. Human comparison against the source is still required.")


if __name__ == "__main__":
    main()
