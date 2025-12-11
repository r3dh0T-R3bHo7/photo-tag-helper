#!/usr/bin/env python3
"""
Photo Tag Suggester

Given a list of image files, extract candidate tokens (filename + EXIF keywords),
rank by frequency, bias toward tags already tracked in kernel.db (photo_tags),
and emit a small set of tags (3-5) for import into Photos.

Usage:
    python3 photo_tag_suggester.py <files...>
    python3 photo_tag_suggester.py --kernel-db /path/to/kernel.db <files...>

Output: comma-separated tag list to stdout.
"""

import argparse
import os
import re
import sqlite3
import subprocess
import json
from collections import Counter
from pathlib import Path
from typing import Iterable, List, Optional, Set, Dict

DEFAULT_DB = Path.home() / "Vaults" / "flatline-codex" / "_project" / "kernel.db"

STOPWORDS = {
    "the",
    "and",
    "for",
    "with",
    "from",
    "into",
    "onto",
    "this",
    "that",
    "but",
    "when",
    "these",
    "those",
    "untitled",
    "image",
    "photo",
    "picture",
    "final",
    "edit",
    "export",
    "same",
    "alike",
    "original",
    "her",
    "clip",
    "next",
    "aesthetic",
    "take",
    "faint",
    "tack",
    "base",
    "skip",
    "hole",
    "prompt",
    "right",
    "style",
    "has",
    "behavior",
    "highly",
    "his",
    "glowing",
    "trailing",
    "refiner",
    "ball",
    "not",
}

TECH_STOPWORDS = {
    "mode",
    "size",
    "f16",
    "remacri",
    "score",
    "control",
    "seed",
    "scale",
    "cfg",
    "cfgscale",
    "ckpt",
    "checkpoint",
    "model",
    "weights",
    "steps",
    "step",
    "sampler",
    "sample",
    "sampling",
    "upscale",
    "upscaler",
    "width",
    "height",
    "dim",
    "dimensions",
    "eta",
    "sigma",
    "sigmas",
    "ddim",
    "euler",
    "karras",
    "sde",
    "tile",
    "tiling",
    "latent",
    "neg",
    "negative",
    "guidance",
    "denoise",
    "strength",
    "fp16",
    "fp32",
    "batch",
    "hires",
    "res",
    "vram",
    "safetensors",
    "sd",
    "sdxl",
}

STYLE_WORDS = {
    "modern",
    "modernist",
    "postmodern",
    "expressionist",
    "expressionism",
    "impressionist",
    "impressionism",
    "surreal",
    "surrealism",
    "cubist",
    "cubism",
    "baroque",
    "rococo",
    "minimalist",
    "minimalism",
    "brutalist",
    "brutalism",
    "bauhaus",
    "ukiyoe",
    "ukiyo-e",
    "neo-noir",
    "noir",
    "gothic",
    "renaissance",
    "neoclassical",
    "popart",
    "pop-art",
    "fauvism",
    "abstract",
    "abstracted",
    "hyperreal",
    "hyperrealism",
    "photoreal",
    "photorealistic",
    "cinematic",
    "a24",
    "goya",
    "van",
    "gogh",
    "vangogh",
    "picasso",
    "dali",
    "klimt",
    "hokusai",
    "rembrandt",
    "caravaggio",
    "chiaroscuro",
    "vermeer",
    "degenerate",
    "bruegel",
    "bosch",
    "mucha",
    "ernst",
    "magritte",
    "pollock",
    "rothko",
    "lichtenstein",
}


def load_db_tags(db_path: Path) -> dict:
    """Return {tag: usage_count} from photo_tags if available."""
    tags = {}
    if not db_path.exists():
        return tags
    try:
        conn = sqlite3.connect(db_path)
        cur = conn.cursor()
        cur.execute("SELECT tag, usage_count FROM photo_tags")
        tags = {row[0]: row[1] for row in cur.fetchall()}
    except Exception:
        tags = {}
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return tags


def normalize_token(t: str) -> str:
    t = t.replace("_", " ")
    t = re.sub(r"[^a-zA-Z0-9\s-]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t.lower()


def group_key_for_file(path: Path) -> str:
    """
    Heuristic grouping key: strip trailing numeric/hash fragments and collapse underscores.
    Example:
      ___1__foo_bar__123456.png -> foo bar
      name_variant_t_98765.png  -> name variant
    """
    stem = path.stem
    parts = [p for p in re.split(r"__+", stem) if p]  # remove leading empty pieces
    if not parts:
        base = stem
    else:
        # Drop last segment if it's mostly digits/short hash
        if re.fullmatch(r"[0-9a-fA-F]{5,}", parts[-1]) or re.fullmatch(r"\d+", parts[-1]):
            parts = parts[:-1]
        base = " ".join(parts)
    base = normalize_token(base)
    base = re.sub(r"\b\d+\b", "", base)  # drop standalone numeric tokens
    base = re.sub(r"\s+t\s*$", "", base)  # drop trailing lone t variants
    base = base.strip()
    return base or stem


def is_valid_token(t: str) -> bool:
    if not t or t in STOPWORDS or t in TECH_STOPWORDS:
        return False
    if len(t) <= 2 or len(t) > 30:
        return False
    # Drop anything containing digits (covers resolutions like 1024x1024)
    if re.search(r"\d", t):
        return False
    if not re.search(r"[a-zA-Z]", t):
        return False
    return True


def extract_tokens_from_filename(path: Path) -> List[str]:
    raw = normalize_token(path.stem)
    parts = raw.split()
    return [p for p in parts if is_valid_token(p)]


def extract_tokens_from_exif(path: Path) -> List[str]:
    """Use exiftool to pull keywords/subject/XPKeywords and descriptions if available."""
    if not shutil.which("exiftool"):
        return []
    try:
        proc = subprocess.run(
            [
                "exiftool",
                "-Keywords",
                "-Subject",
                "-XPKeywords",
                "-Title",
                "-ImageDescription",
                "-Description",
                "-Headline",
                "-XMP:Description",
                "-s3",
                str(path),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        raw = proc.stdout
        tokens = re.split(r"[,\n;]+", raw)
        out = []
        for t in tokens:
            t_norm = normalize_token(t)
            if not t_norm:
                continue
            for part in t_norm.split():
                if is_valid_token(part):
                    out.append(part)
        return out
    except Exception:
        return []


def choose_tags(
    all_tokens: List[str],
    db_freq: dict,
    min_tags: int = 3,
    max_tags: int = 6,
    style_boost: int = 3,
    top_downweight: float = 0.5,
    ensure_style: bool = True,
) -> List[str]:
    if not all_tokens:
        return []

    freq = Counter(all_tokens)

    # Boost style words
    for t in list(freq.keys()):
        if t in STYLE_WORDS:
            freq[t] += style_boost

    # Downweight the single most frequent token to avoid dominance
    if freq and 0 < top_downweight < 1:
        top_token, top_count = freq.most_common(1)[0]
        if top_count > 1:
            freq[top_token] = max(1, int(top_count * top_downweight))

    unique_count = len(freq)
    target_n = max(min_tags, min(max_tags, max(1, int((unique_count * 0.2) + 0.5))))

    # Style candidate list (post-boost/downweight)
    style_candidates = [(t, freq[t]) for t in freq if t in STYLE_WORDS]
    style_candidates.sort(key=lambda x: (-x[1], x[0]))

    # Prefer tags seen in DB, ordered by db usage then local freq.
    db_tags = [(t, db_freq.get(t, 0), freq[t]) for t in freq if t in db_freq]
    db_tags.sort(key=lambda x: (-x[1], -x[2], x[0]))

    chosen: List[str] = []

    # Reserve a style slot if available
    if ensure_style and style_candidates:
        chosen.append(style_candidates[0][0])

    # Fill from DB-biased tags next
    for t, _, _ in db_tags:
        if t not in chosen:
            chosen.append(t)
        if len(chosen) >= target_n:
            break

    if len(chosen) < target_n:
        remaining = [
            t for t, c in freq.most_common() if t not in chosen and t not in STOPWORDS
        ]
        for t in remaining:
            chosen.append(t)
            if len(chosen) >= target_n:
                break

    # Dedup and cap
    seen: Set[str] = set()
    final: List[str] = []
    for t in chosen:
        if t not in seen:
            final.append(t)
            seen.add(t)
        if len(final) >= max_tags:
            break
    return final


def main():
    parser = argparse.ArgumentParser(description="Suggest tags for Photos import.")
    parser.add_argument("--kernel-db", type=Path, default=DEFAULT_DB, help="Path to kernel.db")
    parser.add_argument("--style-boost", type=int, default=3, help="Extra weight for known style words")
    parser.add_argument("--downweight-top", type=float, default=0.5, help="Downweight factor for the single most frequent token (0-1, <1 to dampen)")
    parser.add_argument("--min-tags", type=int, default=3, help="Minimum tags to return (default 3)")
    parser.add_argument("--max-tags", type=int, default=6, help="Maximum tags to return (cap at 10)")
    parser.add_argument("--no-ensure-style", action="store_true", help="Disable forcing one style tag if available")
    parser.add_argument("--json", action="store_true", help="Output JSON instead of text")
    parser.add_argument("files", nargs="+", help="Image files to analyze")
    args = parser.parse_args()

    image_exts = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".heic", ".heif", ".bmp"}

    files: List[Path] = []
    for p in args.files:
        path = Path(p)
        if path.is_file() and path.suffix.lower() in image_exts:
            files.append(path)
        elif path.is_dir():
            # Include immediate image files in the directory
            for child in sorted(path.iterdir()):
                if child.is_file() and child.suffix.lower() in image_exts:
                    files.append(child)
    if not files:
        print("")
        return

    db_freq = load_db_tags(args.kernel_db)

    min_tags = max(1, args.min_tags)
    max_tags = min(10, max(min_tags, args.max_tags))

    # Group files by heuristic key to cluster similar filenames
    groups: Dict[str, List[Path]] = {}
    for f in files:
        key = group_key_for_file(f)
        groups.setdefault(key, []).append(f)

    outputs = []
    for key, group_files in groups.items():
        tokens: List[str] = []
        for f in group_files:
            tokens.extend(extract_tokens_from_filename(f))
            tokens.extend(extract_tokens_from_exif(f))

        suggested = choose_tags(
            tokens,
            db_freq,
            min_tags=min_tags,
            max_tags=max_tags,
            style_boost=args.style_boost,
            top_downweight=args.downweight_top,
            ensure_style=not args.no_ensure_style,
        )
        outputs.append((key, suggested, group_files))

    if args.json:
        data = []
        for key, suggested, group_files in outputs:
            data.append({
                "key": key,
                "tags": suggested,
                "files": [str(p) for p in group_files],
            })
        print(json.dumps(data, indent=2))
    else:
        # Print group-by-group
        for key, suggested, group_files in outputs:
            print(f"# {key} ({len(group_files)} files)")
            for gf in group_files:
                print(f"- {gf}")
            print(f"tags: {','.join(suggested)}")
            print("")


if __name__ == "__main__":
    import shutil

    main()
