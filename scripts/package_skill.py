#!/usr/bin/env python3
"""
package_skill.py
Validates fa-book-translator against Agent Skills (agentskills.io) and Gemini Web
(gemini.google.com) requirements, and packages clean .zip archives.

Supports two archive layouts (--layout):
  - folder (default): places skill inside `<skill-name>/SKILL.md` (for Antigravity / OpenCode / IDE)
  - root            : places `SKILL.md` directly at archive root (for Gemini Web Upload)

Checks performed:
  - SKILL.md exists with strictly valid YAML frontmatter
  - `name` matches ^[a-z0-9]+(-[a-z0-9]+)*$ and <= 64 chars
  - `description` is non-empty and <= 1024 chars
  - `compatibility` (if present) <= 500 chars
  - SKILL.md <= 500 lines recommendation
  - Zero hidden files (.DS_Store, .git), zero Python caches (__pycache__, .pyc)
  - Zero Gemini Web blocked file extensions (.doc, .docx, .ttf, .exe, .zip, etc.)
  - Total uncompressed size well under 100 MB
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import zipfile
from pathlib import Path

try:
    import yaml
except ImportError:
    yaml = None

SKILL_DIR = Path(__file__).resolve().parent.parent

BLOCKED_EXTENSIONS = {
    ".doc", ".xls", ".ppt", ".docx", ".xlsx", ".pptx",
    ".ts", ".tsx", ".jsx", ".php", ".rb", ".swift", ".sql",
    ".cs", ".kt", ".kts", ".r", ".scala",
    ".pyc", ".pyo", ".so", ".dll", ".exe", ".bin",
    ".ttf", ".otf", ".woff", ".woff2",
    ".mp3", ".wav", ".mp4", ".mov", ".avi", ".mkv",
    ".zip", ".tar", ".gz", ".7z", ".rar",
}

SKIP_DIRS = {"__pycache__", ".git", ".serena", ".pytest_cache", "node_modules"}
SKIP_FILES = {".DS_Store", "Thumbs.db"}
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def parse_frontmatter(skill_md_path: Path) -> tuple[dict | None, list[str]]:
    errors: list[str] = []
    text = skill_md_path.read_text(encoding="utf-8-sig")
    if not text.startswith("---"):
        return None, ["SKILL.md must start with YAML frontmatter delimiter '---'."]

    parts = text.split("---", 2)
    if len(parts) < 3:
        return None, ["SKILL.md frontmatter is missing a closing '---' delimiter."]

    fm_raw = parts[1]
    if yaml is not None:
        try:
            data = yaml.safe_load(fm_raw)
        except Exception as exc:
            return None, [f"SKILL.md YAML frontmatter failed strict parsing: {exc}"]
        if not isinstance(data, dict):
            return None, ["SKILL.md frontmatter must be a YAML mapping."]
        return data, errors

    data = {}
    for line in fm_raw.strip().splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        m = re.match(r"^([a-zA-Z0-9_-]+)\s*:\s*(.*)$", line)
        if not m:
            errors.append(f"Unrecognized frontmatter line: {line}")
            continue
        val = m.group(2).strip()
        if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
            val = val[1:-1]
        elif ": " in val:
            errors.append(f"Unquoted ': ' in frontmatter field '{m.group(1)}' breaks strict YAML parsers.")
        data[m.group(1)] = val
    return data, errors


def validate_skill(skill_dir: Path) -> tuple[str, list[Path], list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    included_files: list[Path] = []
    skill_name = skill_dir.name

    skill_md = skill_dir / "SKILL.md"
    if not skill_md.exists():
        return skill_name, [], ["Missing required SKILL.md in skill root."], []

    fm, fm_errors = parse_frontmatter(skill_md)
    errors.extend(fm_errors)

    if fm:
        name = str(fm.get("name", "")).strip()
        desc = str(fm.get("description", "")).strip()
        compat = str(fm.get("compatibility", "")).strip()

        if not name:
            errors.append("Frontmatter missing required field: name")
        else:
            skill_name = name
            if len(name) > 64:
                errors.append(f"Frontmatter 'name' exceeds 64 chars ({len(name)}).")
            if not NAME_RE.match(name):
                errors.append(f"Frontmatter 'name' must be lowercase alphanumeric + hyphens: '{name}'.")
            if name != skill_dir.name:
                warnings.append(f"Skill directory '{skill_dir.name}' differs from frontmatter name '{name}'.")

        if not desc:
            errors.append("Frontmatter missing required field: description")
        elif len(desc) > 1024:
            errors.append(f"Frontmatter 'description' exceeds 1024 chars ({len(desc)}).")

        if compat and len(compat) > 500:
            errors.append(f"Frontmatter 'compatibility' exceeds 500 chars ({len(compat)}).")

    body_lines = len(skill_md.read_text(encoding="utf-8-sig").splitlines())
    if body_lines > 500:
        warnings.append(f"SKILL.md has {body_lines} lines (agentskills.io recommends <= 500 lines).")

    total_bytes = 0
    for root, dirs, files in os.walk(skill_dir):
        root_p = Path(root)
        for d in list(dirs):
            if d in SKIP_DIRS or d.startswith("."):
                warnings.append(f"Excluded hidden/cache directory: {(root_p / d).relative_to(skill_dir)}")
                dirs.remove(d)
        dirs.sort()

        for fname in sorted(files):
            fpath = root_p / fname
            rel = fpath.relative_to(skill_dir)
            if fname in SKIP_FILES or fname.startswith("."):
                warnings.append(f"Excluded hidden/system file: {rel}")
                continue
            if fpath.suffix.lower() in BLOCKED_EXTENSIONS:
                errors.append(f"Blocked/unsupported file extension for Gemini Web: {rel}")
                continue
            total_bytes += fpath.stat().st_size
            included_files.append(fpath)

    if total_bytes > 100 * 1024 * 1024:
        errors.append(f"Package size ({total_bytes / (1024*1024):.1f} MB) exceeds Gemini Web's 100 MB limit.")

    return skill_name, included_files, errors, warnings


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate & package fa-book-translator for IDE and Gemini Web")
    parser.add_argument("--skill-dir", default=str(SKILL_DIR), help="Path to skill directory")
    parser.add_argument("--layout", choices=["folder", "root"], default="folder", help="ZIP layout: folder (<name>/SKILL.md) or root (SKILL.md at root for Gemini Web)")
    parser.add_argument("--output", default=None, help="Output .zip path")
    parser.add_argument("--check-only", action="store_true", help="Only validate without writing a .zip archive")
    args = parser.parse_args()

    sdir = Path(args.skill_dir).resolve()
    skill_name, files, errors, warnings = validate_skill(sdir)

    print(f"Validating skill package: {sdir}")
    for w in warnings:
        print(f"  [WARNING] {w}")
    for e in errors:
        print(f"  [ERROR]   {e}")

    if errors:
        print(f"\nValidation failed with {len(errors)} error(s).")
        return 1

    total_kb = sum(f.stat().st_size for f in files) / 1024
    print(f"Validation PASSED ({len(files)} files, {total_kb:.1f} KB total).")

    if args.output and not args.check_only:
        out_zip = Path(args.output).resolve()
        out_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for f in files:
                rel = f.relative_to(sdir).as_posix()
                arcname = f"{skill_name}/{rel}" if args.layout == "folder" else rel
                zf.write(f, arcname)
        print(f"Built skill archive ({args.layout} layout): {out_zip} ({out_zip.stat().st_size / 1024:.1f} KB)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
