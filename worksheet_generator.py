import copy
import io
import math
import random
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


try:
    APP_DIR = Path(__file__).resolve().parent
except NameError:
    APP_DIR = Path.cwd()

SDCARD_DIR = Path("/sdcard/worksheet_factory")
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}

GRADE_LEVELS = {
    "Pre-K (Ages 3-4)": {"min_n": 1, "max_n": 5, "max_add": 5, "grade_tag": "Pre-K"},
    "Kindergarten (Ages 5-6)": {"min_n": 1, "max_n": 10, "max_add": 10, "grade_tag": "Kindergarten"},
    "Grade 1 (Ages 6-7)": {"min_n": 1, "max_n": 15, "max_add": 15, "grade_tag": "Grade 1"},
    "Grade 2 (Ages 7-8)": {"min_n": 2, "max_n": 20, "max_add": 20, "grade_tag": "Grade 2"},
    "Grade 3 (Ages 8-9)": {"min_n": 3, "max_n": 25, "max_add": 25, "grade_tag": "Grade 3"},
}

DIFFICULTY_PROFILES = {
    "Easy": {"label": "Easy", "scale": 0.65, "rows_boost": -1},
    "Medium": {"label": "Medium", "scale": 1.0, "rows_boost": 0},
    "Challenge": {"label": "Challenge", "scale": 1.35, "rows_boost": 1},
}

FRAME_OPTIONS = {
    "Auto (Varied)": -1,
    "Rounded Frame": 0,
    "Double Dashed Frame": 1,
    "Pill Frame": 2,
    "Top-Bottom Bar Frame": 3,
    "Starburst Corner Frame": 4,
    "Scallop Ribbon Frame": 5,
    "Notebook Stitch Frame": 6,
    "Polka Border Frame": 7,
    "Dotted Pastel Frame": 8,
}

PALETTES = [
    ("#0F172A", "#F8FAFC"),
    ("#1E3A8A", "#EFF6FF"),
    ("#14532D", "#F0FDF4"),
    ("#9A3412", "#FFF7ED"),
    ("#5B21B6", "#F5F3FF"),
    ("#0E7490", "#ECFEFF"),
    ("#9D174D", "#FDF2F8"),
    ("#854D0E", "#FEFCE8"),
]

FALLBACK_KEYS = [
    "dolphin", "cat", "bear", "dinosaur", "turtle", "dog",
    "elephant", "lion", "frog", "owl", "fox", "rabbit",
    "panda", "monkey", "penguin", "duck", "koala", "giraffe",
]

_FONT_DISCOVERY_CACHE: dict[str, dict[str, str]] = {}
_REGISTERED_PDF_FONTS: set[str] = set()
_PIL_FONT_CACHE: dict[tuple[int, bool], ImageFont.ImageFont | ImageFont.FreeTypeFont] = {}
_SCAN_CACHE: dict[str, dict[str, list[Path]]] = {}
_READER_CACHE: dict[str, tuple[ImageReader, tuple[float, float]] | None] = {}


@dataclass
class WorksheetConfig:
    grade_level: str = "Kindergarten (Ages 5-6)"
    subject: str = "Math"
    topic_choice: str = "ALL_IN_GRADE"
    difficulty: str = "Medium"
    selected_topics: list[str] = field(default_factory=list)
    selected_categories: list[str] = field(default_factory=list)
    total_pages: int = 25
    seed: int = 2026
    topic_order_mode: str = "Varied Every Page"
    include_answer_key: bool = True
    frame_style: str = "Auto (Varied)"
    font_choice: str = "Auto (Default)"


@dataclass
class PageData:
    page_num: int
    topic: str
    format_kind: str
    title: str
    instruction: str
    layout_id: int
    accent_hex: str
    tint_hex: str
    badge_src: tuple[str, str | None]
    items: list[dict] = field(default_factory=list)
    extra: dict = field(default_factory=dict)


def _build_diverse_topics_for_grade(grade_tag: str) -> dict[str, tuple[str, str, str]]:
    if grade_tag == "Pre-K":
        specs = [
            ("Count Sets & Write Numerals", "Count the pictures in each box and write the number.", "count_box"),
            ("Compare Groups (>, <, =)", "Compare both sides and write >, <, or =.", "compare_sym"),
            ("Match Pictures to Numbers", "Count the pictures on the left and match to the number.", "match_num"),
            ("Find the Larger Group", "Look at both groups and write the greater number.", "pick_max"),
            ("Find the Smaller Group", "Look at both groups and write the smaller number.", "pick_min"),
            ("Simple Addition to 5", "Add the numbers and write the sum in the box.", "add_row"),
            ("Simple Subtraction Within 5", "Subtract to find how many are left.", "sub_row"),
            ("Doubles Within 5", "Add the same number to itself and write the sum.", "double_add"),
            ("Number Before (1–5)", "Write the number that comes right before in the box.", "missing_before"),
            ("Number After (1–5)", "Write the number that comes right after in the box.", "missing_after"),
            ("Visual Repeating Patterns", "Look at the pattern and circle A, B, or C for what comes next.", "pattern_abc"),
            ("Counting On +1 / -1", "Solve the quick step and write the answer.", "num_step_add"),
        ]
    elif grade_tag == "Kindergarten":
        specs = [
            ("Count & Cardinality to 10", "Count the objects in each box and write the number.", "count_box"),
            ("Compare Quantities (>, <, =)", "Compare both sides and write >, <, or = in the middle box.", "compare_sym"),
            ("Match Sets to Digits", "Count the objects on the left and match to the number.", "match_num"),
            ("Greater Number Challenge", "Compare both sides and write the greater number.", "pick_max"),
            ("Less Number Challenge", "Compare both sides and write the smaller number.", "pick_min"),
            ("Addition Within 10", "Solve each addition problem and write the sum in the box.", "add_row"),
            ("Subtraction Within 10", "Solve each subtraction problem and write the answer in the box.", "sub_row"),
            ("Doubles Facts to 10", "Add the number to itself and write the sum.", "double_add"),
            ("Missing Addend Within 10", "Write the missing number to complete the sum.", "missing_add_part"),
            ("Missing Subtrahend Within 10", "Write the missing number to complete the subtraction.", "missing_sub_part"),
            ("Number Before Check", "Write the number that comes right before in the box.", "missing_before"),
            ("Next Number in Sequence", "Write the number that comes right after in the box.", "missing_after"),
            ("Pattern Sequences (A, B, C)", "Look at the pattern and circle A, B, or C for what comes next.", "pattern_abc"),
            ("Mixed Add & Subtract Steps", "Solve each problem carefully and write the answer.", "num_step_sub"),
        ]
    elif grade_tag == "Grade 1":
        specs = [
            ("Count & Group Objects to 15", "Count the objects in each box and write the number.", "count_box"),
            ("Compare Numbers & Sets (>, <, =)", "Compare both sides and write >, <, or =.", "compare_sym"),
            ("Match Quantities to Numbers", "Count the objects on the left and match to the number.", "match_num"),
            ("Greater & Lesser Comparison", "Compare both sides and write the greater number.", "pick_max"),
            ("Smaller Value Comparison", "Compare both sides and write the smaller number.", "pick_min"),
            ("Addition Within 20", "Solve each addition problem and write the sum in the box.", "add_row"),
            ("Subtraction Within 20", "Solve each subtraction problem and write the answer in the box.", "sub_row"),
            ("Missing Addend Equations", "Write the missing addend to complete the equation.", "missing_add_part"),
            ("Missing Number Subtraction", "Write the missing number to complete the subtraction.", "missing_sub_part"),
            ("Add Three Whole Numbers", "Add all three numbers together and write the total.", "triple_add"),
            ("Skip Counting by 2s", "Complete the skip-counting by 2s in the box.", "skip_count_2"),
            ("Even or Odd Numbers", "Write EVEN or ODD in the box for each number.", "even_odd"),
            ("Pattern Completion (A/B/C)", "Follow the visual pattern and circle A, B, or C.", "pattern_abc"),
            ("Number Before & After Drills", "Write the number that comes right after in the box.", "missing_after"),
        ]
    elif grade_tag == "Grade 2":
        specs = [
            ("Count & Group Sets to 20", "Count the objects in each box and write the number.", "count_box"),
            ("Compare Values (>, <, =)", "Compare both sides and write >, <, or =.", "compare_sym"),
            ("Greater Value Comparison", "Compare both sides and write the greater number.", "pick_max"),
            ("Lesser Value Comparison", "Compare both sides and write the smaller number.", "pick_min"),
            ("Mental Addition Within 20", "Solve each addition problem and write the sum in the box.", "add_row"),
            ("Mental Subtraction Within 20", "Solve each subtraction problem and write the answer in the box.", "sub_row"),
            ("Missing Addend to 20", "Write the missing addend that completes the sum.", "missing_add_part"),
            ("Missing Number Subtraction", "Write the missing number for the subtraction.", "missing_sub_part"),
            ("Three-Number Addition", "Add all three numbers together and write the sum.", "triple_add"),
            ("Two-Step Add & Subtract", "Add the first two numbers, subtract the third, and write the answer.", "add_sub_mix"),
            ("Skip Count by 2s & 5s", "Complete the skip-counting by 5s in the box.", "skip_count_5"),
            ("Even & Odd Identification", "Write EVEN or ODD in the box for each number.", "even_odd"),
            ("Visual Pattern Rules (A/B/C)", "Look at the pattern and circle A, B, or C.", "pattern_abc"),
        ]
    else:
        specs = [
            ("Count & Array Sets to 25", "Count the objects in each box and write the number.", "count_box"),
            ("Compare Values (>, <, =)", "Compare both sides and write >, <, or =.", "compare_sym"),
            ("Greater Number Challenge", "Compare both sides and write the greater number.", "pick_max"),
            ("Smaller Number Challenge", "Compare both sides and write the smaller number.", "pick_min"),
            ("Addition Within 25", "Solve each addition problem and write the sum in the box.", "add_row"),
            ("Subtraction Within 25", "Solve each subtraction problem and write the answer in the box.", "sub_row"),
            ("Equal Groups Multiplication", "Multiply the equal groups and write the total in the box.", "mul_groups"),
            ("Missing Addend Equations", "Write the missing number to complete the addition.", "missing_add_part"),
            ("Missing Number Subtraction", "Write the missing number for the subtraction.", "missing_sub_part"),
            ("Three-Term Addition", "Add all three numbers and write the total sum.", "triple_add"),
            ("Two-Step Mixed Operations", "Add the first two numbers, subtract the third, and write the answer.", "add_sub_mix"),
            ("Skip Counting by 5s & 10s", "Complete the skip-counting by 10s in the box.", "skip_count_10"),
            ("Even or Odd Numbers", "Write EVEN or ODD in the box for each number.", "even_odd"),
            ("Pattern Choices (A/B/C)", "Follow the visual sequence and circle A, B, or C.", "pattern_abc"),
        ]

    prefix = grade_tag.lower().replace(" ", "_").replace("-", "_")
    out: dict[str, tuple[str, str, str]] = {}
    for idx, (title, inst, kind) in enumerate(specs, start=1):
        key = f"{prefix}_t{idx:02d}"
        out[key] = (f"{idx}. {title}", inst, kind)
    return out


GRADE_TOPICS: dict[str, dict[str, tuple[str, str, str]]] = {
    grade_name: _build_diverse_topics_for_grade(meta["grade_tag"])
    for grade_name, meta in GRADE_LEVELS.items()
}

TOPICS: dict[str, tuple[str, str, str]] = {}
for _g_topics in GRADE_TOPICS.values():
    TOPICS.update(_g_topics)


def get_topics_for_grade(grade_level: str) -> dict[str, tuple[str, str, str]]:
    if grade_level in GRADE_TOPICS:
        return dict(GRADE_TOPICS[grade_level])
    return dict(GRADE_TOPICS["Kindergarten (Ages 5-6)"])


def discover_available_fonts(extra_font_path: Path | str | None = None) -> dict[str, str]:
    cache_key = str(Path(extra_font_path).resolve()) if extra_font_path else "__default__"
    if cache_key in _FONT_DISCOVERY_CACHE:
        return dict(_FONT_DISCOVERY_CACHE[cache_key])

    fonts: dict[str, str] = {}
    search_files: list[Path] = []

    if extra_font_path:
        ep = Path(extra_font_path)
        if ep.exists() and ep.is_file():
            search_files.append(ep)

    for base in (APP_DIR, SDCARD_DIR):
        for sub in (base, base / "fonts"):
            if sub.exists() and sub.is_dir():
                for p in sorted(sub.rglob("*.ttf"), key=lambda x: x.name.lower()):
                    if p not in search_files:
                        search_files.append(p)

    for p in search_files:
        label = p.stem
        if label in fonts and str(fonts[label]) != str(p):
            label = f"{p.stem} ({p.parent.name})"
        fonts[label] = str(p)

    _FONT_DISCOVERY_CACHE[cache_key] = dict(fonts)
    return fonts


def register_display_font(
    font_choice: str = "Auto (Default)",
    custom_font_path: Path | str | None = None,
) -> str:
    safe_tag = "".join(ch if ch.isalnum() else "_" for ch in (font_choice or "default"))[:24]
    font_name = f"WorksheetDisplayFont_{safe_tag}"
    if font_name in _REGISTERED_PDF_FONTS:
        return font_name

    available = discover_available_fonts(extra_font_path=custom_font_path)
    chosen_path: str | None = None
    if custom_font_path and Path(custom_font_path).exists():
        chosen_path = str(custom_font_path)
    elif font_choice and font_choice != "Auto (Default)" and font_choice in available:
        chosen_path = available[font_choice]
    elif available:
        chosen_path = next(iter(available.values()))

    if chosen_path:
        try:
            pdfmetrics.registerFont(TTFont(font_name, chosen_path))
            _REGISTERED_PDF_FONTS.add(font_name)
            return font_name
        except Exception:
            pass
    return "Helvetica-Bold"


def _load_pil_font(size: int, bold: bool = False):
    sz = max(18, int(size))
    key = (sz, bool(bold))
    cached = _PIL_FONT_CACHE.get(key)
    if cached is not None:
        return cached

    candidates = [
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf") if bold else Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf") if bold else Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
        APP_DIR / "fonts" / "KGPrimaryPenmanship.ttf",
        SDCARD_DIR / "fonts" / "KGPrimaryPenmanship.ttf",
    ]
    for fp in candidates:
        if fp.exists():
            try:
                font_obj = ImageFont.truetype(str(fp), size=sz)
                _PIL_FONT_CACHE[key] = font_obj
                return font_obj
            except Exception:
                continue
    fb = ImageFont.load_default()
    _PIL_FONT_CACHE[key] = fb
    return fb


def _fit_font_to_width(text: str, max_width: int, start_size: int, bold: bool = True):
    sz = start_size
    while sz >= 28:
        f = _load_pil_font(sz, bold=bold)
        bbox = f.getbbox(text)
        if (bbox[2] - bbox[0]) <= max_width:
            return f
        sz -= 4
    return _load_pil_font(28, bold=bold)


def scan_categorized_images(
    extra_category_dirs: dict[str, Path] | None = None,
) -> dict[str, list[Path]]:
    cache_sig = "|".join(
        f"{k}={Path(v).resolve()}" for k, v in sorted((extra_category_dirs or {}).items())
    ) or "__default__"
    if cache_sig in _SCAN_CACHE:
        return {k: list(v) for k, v in _SCAN_CACHE[cache_sig].items()}

    categories: dict[str, list[Path]] = {}
    seen_resolved: set[Path] = set()

    def add_file(cat_name: str, file_path: Path):
        if not file_path.is_file() or file_path.suffix.lower() not in IMAGE_EXTENSIONS:
            return
        rp = file_path.resolve()
        if rp in seen_resolved:
            return
        seen_resolved.add(rp)
        clean_cat = cat_name.strip().replace("_", " ").title() or "General"
        categories.setdefault(clean_cat, []).append(file_path)

    if extra_category_dirs:
        for cat_name, folder in extra_category_dirs.items():
            if folder.exists() and folder.is_dir():
                for p in sorted(folder.rglob("*"), key=lambda x: str(x).lower()):
                    add_file(cat_name, p)

    roots = [
        APP_DIR / "assets",
        APP_DIR / "images",
        SDCARD_DIR / "assets",
        SDCARD_DIR / "images",
    ]

    for root in roots:
        if not root.exists() or not root.is_dir():
            continue
        for item in sorted(root.iterdir(), key=lambda x: x.name.lower()):
            if item.is_file():
                add_file("General", item)
            elif item.is_dir():
                if item.name.lower() == "color":
                    subdirs = [sub for sub in item.iterdir() if sub.is_dir()]
                    if subdirs:
                        for sub in sorted(subdirs, key=lambda x: x.name.lower()):
                            for p in sorted(sub.rglob("*"), key=lambda x: str(x).lower()):
                                add_file(sub.name, p)
                    else:
                        for p in sorted(item.rglob("*"), key=lambda x: str(x).lower()):
                            add_file("Animals (Color)", p)
                else:
                    for p in sorted(item.rglob("*"), key=lambda x: str(x).lower()):
                        add_file(item.name, p)

    for cat in categories:
        categories[cat].sort(key=lambda x: x.name.lower())

    _SCAN_CACHE[cache_sig] = {k: list(v) for k, v in categories.items()}
    return {k: list(v) for k, v in categories.items()}


def get_pool_for_categories(
    categories_map: dict[str, list[Path]],
    selected_categories: list[str] | None,
) -> list[Path]:
    pool: list[Path] = []
    seen: set[Path] = set()
    target_cats = (
        [c for c in selected_categories if c in categories_map]
        if selected_categories
        else list(categories_map.keys())
    )
    for cat in target_cats:
        for p in categories_map.get(cat, []):
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                pool.append(p)
    return pool


def pick_unique_sources(
    num_items: int,
    rng: random.Random,
    image_pool: list[Path],
) -> list[tuple[str, str | None]]:
    selected: list[tuple[str, str | None]] = []
    used_paths: set[Path] = set()
    if image_pool:
        sample_n = min(num_items, len(image_pool))
        for img_path in rng.sample(image_pool, sample_n):
            rp = img_path.resolve()
            if rp not in used_paths:
                used_paths.add(rp)
                selected.append((img_path.stem, str(img_path)))

    if len(selected) < num_items:
        used_keys = {k for k, _ in selected}
        fb = list(FALLBACK_KEYS)
        rng.shuffle(fb)
        for k in fb:
            if len(selected) >= num_items:
                break
            if k not in used_keys:
                used_keys.add(k)
                selected.append((k, None))

    while len(selected) < num_items:
        idx_num = len(selected) + 1
        selected.append((f"critter_{idx_num}", None))

    return selected


def _number_range(cfg: WorksheetConfig, grade_tag: str) -> tuple[int, int]:
    g = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])
    d = DIFFICULTY_PROFILES.get(cfg.difficulty, DIFFICULTY_PROFILES["Medium"])
    low = g["min_n"]
    high = max(low + 3, int(round(g["max_n"] * d["scale"])))
    if cfg.difficulty == "Easy":
        high = max(low + 2, min(g["max_n"], high))
    elif cfg.difficulty == "Challenge":
        high = min(30, max(g["max_n"] + 2, high))
    return low, min(30, high)


def _row_count_for_grade_and_diff(
    cfg: WorksheetConfig,
    grade_tag: str,
    default_even: int = 4,
    default_odd: int = 5,
    variant_index: int = 0,
    rng: random.Random | None = None,
) -> int:
    boost = DIFFICULTY_PROFILES.get(cfg.difficulty, DIFFICULTY_PROFILES["Medium"])["rows_boost"]
    jitter = rng.choice([-1, 0, 1]) if rng is not None else 0
    base = default_even if (variant_index % 2 == 0) else default_odd
    if grade_tag == "Pre-K":
        base = min(4, base)
    return max(3, min(5, base + boost + jitter))


def _clean_label(raw: str) -> str:
    return raw.replace("_", " ").replace("-", " ").strip().title() or "Item"


def _subformats_for_single_topic(base_kind: str, grade_tag: str, difficulty: str) -> list[tuple[str, str, str]]:
    diff_tag = f"{difficulty} Mode"
    if base_kind == "count_box":
        return [
            ("count_box", "Count & Write the Number", "Count the objects in each box and write the total."),
            ("match_num", "Count & Match to Number", "Count the objects on the left and match to the number."),
            ("pick_max", "Which Group Has More?", "Compare both groups and write the greater number."),
            ("pick_min", "Which Group Has Fewer?", "Compare both groups and write the smaller number."),
            ("compare_sym", "Compare Groups (>, <, =)", "Compare left and right groups and write >, <, or =."),
        ]
    if base_kind in ("add_row", "double_add", "triple_add", "missing_add_part"):
        opts = [
            ("add_row", "Addition Practice", "Solve each addition problem and write the sum."),
            ("double_add", "Doubles Facts", "Add the number to itself and write the sum."),
            ("missing_add_part", "Missing Addend", "Write the missing number to complete the sum."),
        ]
        if grade_tag in ("Grade 1", "Grade 2", "Grade 3") or difficulty != "Easy":
            opts.append(("triple_add", "Three-Number Addition", "Add all three numbers together and write the total."))
        return opts
    if base_kind in ("sub_row", "missing_sub_part", "add_sub_mix"):
        opts = [
            ("sub_row", "Subtraction Practice", "Subtract the second number from the first and write what remains."),
            ("missing_sub_part", "Missing Number Subtraction", "Write the missing number to complete the subtraction."),
        ]
        if grade_tag in ("Grade 2", "Grade 3") or difficulty == "Challenge":
            opts.append(("add_sub_mix", "Two-Step Add & Subtract", "Add the first two numbers, subtract the third, and write the answer."))
        return opts
    if base_kind in ("missing_before", "missing_after", "skip_count_2", "skip_count_5", "skip_count_10", "even_odd"):
        opts = [
            ("missing_before", "Number Before", "Write the number that comes right before in the box."),
            ("missing_after", "Number After", "Write the number that comes right after in the box."),
            ("even_odd", "Even or Odd Check", "Write EVEN or ODD in the box for each number."),
        ]
        if grade_tag in ("Grade 1", "Grade 2", "Grade 3"):
            opts.append(("skip_count_2", "Skip Count by 2s", "Complete the skip-counting by 2s in the box."))
        if grade_tag in ("Grade 2", "Grade 3"):
            opts.append(("skip_count_5", "Skip Count by 5s", "Complete the skip-counting by 5s in the box."))
        if grade_tag == "Grade 3":
            opts.append(("skip_count_10", "Skip Count by 10s", "Complete the skip-counting by 10s in the box."))
        return opts
    return [
        (base_kind, f"Varied Practice ({diff_tag})", "Solve each problem carefully and write your answer."),
        ("compare_sym", "Compare Quantities (>, <, =)", "Compare both sides and write >, <, or =."),
        ("pattern_abc", "Pattern Recognition (A/B/C)", "Look at the pattern and circle A, B, or C for what comes next."),
        ("add_row", "Addition Fluency", "Solve each addition problem and write the sum."),
        ("sub_row", "Subtraction Fluency", "Solve each subtraction problem and write the answer."),
    ]


def _item_signature(item: dict) -> str:
    if "tokens" in item and item["tokens"]:
        tok_part = " ".join(f"{t_type}:{t_val}" for t_type, t_val in item["tokens"])
        return f"{item.get('kind', '')}|{tok_part}|{item.get('answer', '')}"
    if "left_n" in item and "right_n" in item:
        return f"{item.get('kind', '')}|{item.get('op_sym', '')}|{item['left_n']}|{item['right_n']}|{item.get('answer', '')}"
    if "count" in item:
        src_key = (item.get("src") or ("", ""))[0]
        return f"{item.get('kind', '')}|{src_key}|{item['count']}|{item.get('answer', '')}"
    if "seq" in item:
        seq_key = ",".join((s or ("", ""))[0] for s in item.get("seq", []))
        return f"pattern|{seq_key}|{item.get('answer', '')}"
    return f"{item.get('idx', '')}|{item.get('answer', '')}"


def _build_expr_item(
    kind: str,
    idx: int,
    src: tuple[str, str | None],
    low: int,
    high: int,
    grade_tag: str,
    difficulty: str,
    rng: random.Random,
    used_sigs: set[str] | None = None,
) -> dict:
    diff_bonus = 0 if difficulty == "Easy" else (2 if difficulty == "Medium" else 6)
    cap_hi = min(30, high + diff_bonus)
    used_set = used_sigs if used_sigs is not None else set()

    tokens: list[tuple[str, str]] = []
    ans = ""
    candidate: dict = {}

    for _ in range(45):
        n1 = rng.randint(low, max(low + 3, cap_hi))
        n2 = rng.randint(1, max(3, min(12, max(3, cap_hi // 2 + 1))))
        n3 = rng.randint(1, max(3, min(8, diff_bonus + 3)))

        if kind == "step_one_more":
            step = 1 if difficulty == "Easy" else rng.randint(1, 3)
            base_v = max(1, min(cap_hi - step, n1))
            tokens = [("txt", f"{base_v} + {step} ="), ("box", "ans")]
            ans = str(base_v + step)
        elif kind == "step_one_less":
            step = 1 if difficulty == "Easy" else rng.randint(1, 3)
            base_v = max(step + 1, min(cap_hi, n1))
            tokens = [("txt", f"{base_v} - {step} ="), ("box", "ans")]
            ans = str(base_v - step)
        elif kind == "missing_before":
            target_n = max(2, min(cap_hi, n1))
            tokens = [("box", "blank"), ("txt", f", {target_n}")]
            ans = str(target_n - 1)
        elif kind == "missing_after":
            start_n = max(1, min(cap_hi - 1, n1))
            tokens = [("txt", f"{start_n},"), ("box", "blank")]
            ans = str(start_n + 1)
        elif kind == "num_step_add":
            a_v = rng.randint(low, max(low + 2, cap_hi - 2))
            b_v = rng.randint(1, max(2, min(12, cap_hi)))
            tokens = [("txt", f"{a_v} + {b_v} ="), ("box", "ans")]
            ans = str(a_v + b_v)
        elif kind == "num_step_sub":
            hi_v = rng.randint(max(3, low + 2), max(5, cap_hi))
            sub_v = rng.randint(1, max(1, hi_v - 1))
            tokens = [("txt", f"{hi_v} - {sub_v} ="), ("box", "ans")]
            ans = str(hi_v - sub_v)
        elif kind == "missing_add_part":
            part_a = rng.randint(1, max(2, cap_hi - 2))
            part_b = rng.randint(1, max(2, min(12, cap_hi)))
            total_v = part_a + part_b
            tokens = [("txt", f"{part_a} +"), ("box", "blank"), ("txt", f"= {total_v}")]
            ans = str(part_b)
        elif kind == "missing_sub_part":
            hi_v = rng.randint(max(4, low + 2), max(6, cap_hi))
            sub_v = rng.randint(1, max(1, hi_v - 1))
            rem_v = hi_v - sub_v
            tokens = [("txt", f"{hi_v} -"), ("box", "blank"), ("txt", f"= {rem_v}")]
            ans = str(sub_v)
        elif kind == "triple_add":
            tokens = [("txt", f"{n1} + {n2} + {n3} ="), ("box", "ans")]
            ans = str(n1 + n2 + n3)
        elif kind == "skip_count_2":
            s0 = rng.randint(1, 14) * 2
            tokens = [("txt", f"{s0}, {s0 + 2},"), ("box", "blank")]
            ans = str(s0 + 4)
        elif kind == "skip_count_5":
            s0 = rng.randint(1, 10) * 5
            tokens = [("txt", f"{s0}, {s0 + 5},"), ("box", "blank")]
            ans = str(s0 + 10)
        elif kind == "skip_count_10":
            s0 = rng.randint(1, 7) * 10
            tokens = [("txt", f"{s0}, {s0 + 10},"), ("box", "blank")]
            ans = str(s0 + 20)
        elif kind == "even_odd":
            val_eo = rng.randint(low, max(low + 6, cap_hi))
            tokens = [("txt", f"{val_eo} ->"), ("box", "ans")]
            ans = "EVEN" if val_eo % 2 == 0 else "ODD"
        elif kind == "add_sub_mix":
            hi_mix = n1 + n2
            sub_part = rng.randint(1, max(1, hi_mix - 1))
            tokens = [("txt", f"{n1} + {n2} - {sub_part} ="), ("box", "ans")]
            ans = str(hi_mix - sub_part)
        else:
            g_cnt = rng.randint(2, 6 if difficulty != "Easy" else 4)
            per_g = rng.randint(2, max(3, min(10, cap_hi // 2 + 1)))
            tokens = [("txt", f"{g_cnt} x {per_g} ="), ("box", "ans")]
            ans = str(g_cnt * per_g)

        candidate = {
            "idx": idx,
            "kind": kind,
            "src": src,
            "tokens": tokens,
            "answer": ans,
        }
        sig = _item_signature(candidate)
        if sig not in used_set:
            used_set.add(sig)
            return candidate

    return candidate


def generate_single_page_data(
    page_num: int,
    topic: str,
    cfg: WorksheetConfig,
    pool: list[Path],
    rng: random.Random,
    variant_index: int = 0,
    secondary_topics: list[str] | None = None,
    global_seen: set[str] | None = None,
) -> PageData:
    base_title, base_inst, base_kind = TOPICS.get(
        topic,
        ("1. Count & Cardinality to 10", "Count the objects in each box and write the number.", "count_box"),
    )
    grade_tag = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])["grade_tag"]
    low, high = _number_range(cfg, grade_tag)
    accent, tint = PALETTES[rng.randrange(len(PALETTES))]
    badge = pick_unique_sources(1, rng, pool)[0]
    layout_id = rng.randint(0, 9999)
    seen_all = global_seen if global_seen is not None else set()
    page_seen: set[str] = set()

    if secondary_topics is not None and len(secondary_topics) == 0:
        sub_choices = _subformats_for_single_topic(base_kind, grade_tag, cfg.difficulty)
        kind, sub_label, sub_inst = sub_choices[variant_index % len(sub_choices)]
        chosen_title = f"US Math ({grade_tag}): {sub_label} • {cfg.difficulty} #{variant_index + 1}"
        chosen_inst = f"{sub_inst} ({grade_tag} • {cfg.difficulty})"
    else:
        kind = base_kind
        chosen_title_base = f"US Math ({grade_tag}): {base_title}"
        chosen_title = (
            chosen_title_base
            if variant_index == 0
            else f"{chosen_title_base} • {cfg.difficulty} Set {variant_index + 1}"
        )
        chosen_inst = f"{base_inst} ({grade_tag} • {cfg.difficulty})"

    page = PageData(
        page_num=page_num,
        topic=topic,
        format_kind=kind,
        title=chosen_title,
        instruction=chosen_inst,
        layout_id=layout_id,
        accent_hex=accent,
        tint_hex=tint,
        badge_src=badge,
    )

    if kind == "count_box":
        if cfg.difficulty == "Easy" or grade_tag == "Pre-K":
            grid_shapes = [(2, 2), (1, 4)]
        elif cfg.difficulty == "Challenge" or grade_tag in ("Grade 2", "Grade 3"):
            grid_shapes = [(2, 3), (3, 3)]
        else:
            grid_shapes = [(2, 2), (2, 3)]
        rows, cols = grid_shapes[(layout_id + variant_index) % len(grid_shapes)]
        n = rows * cols
        srcs = pick_unique_sources(n, rng, pool)
        page.extra = {"rows": rows, "cols": cols, "box_flip": bool((layout_id + variant_index) % 2)}

        for i in range(n):
            cnt = rng.randint(low, high)
            for _ in range(30):
                cand_cnt = rng.randint(low, high)
                cand_item = {"idx": i + 1, "src": srcs[i], "count": cand_cnt, "answer": str(cand_cnt)}
                sig = _item_signature(cand_item)
                if sig not in page_seen and sig not in seen_all:
                    cnt = cand_cnt
                    break
            item = {"idx": i + 1, "src": srcs[i], "count": cnt, "answer": str(cnt)}
            sig = _item_signature(item)
            page_seen.add(sig)
            seen_all.add(sig)
            page.items.append(item)

    elif kind == "compare_sym":
        rows = _row_count_for_grade_and_diff(cfg, grade_tag, default_even=4, default_odd=4, variant_index=variant_index, rng=rng)
        srcs = pick_unique_sources(rows * 2, rng, pool)
        for i in range(rows):
            ln, rn = rng.randint(low, high), rng.randint(low, high)
            for _ in range(30):
                a_t, b_t = rng.randint(low, high), rng.randint(low, high)
                if i % 3 == 0:
                    b_t = a_t
                sym_t = ">" if a_t > b_t else ("<" if a_t < b_t else "=")
                cand = {
                    "idx": i + 1,
                    "left_src": srcs[2 * i],
                    "right_src": srcs[2 * i + 1],
                    "left_n": a_t,
                    "right_n": b_t,
                    "answer": sym_t,
                }
                sig = _item_signature(cand)
                if sig not in page_seen and sig not in seen_all:
                    ln, rn = a_t, b_t
                    break
            sym = ">" if ln > rn else ("<" if ln < rn else "=")
            item = {
                "idx": i + 1,
                "left_src": srcs[2 * i],
                "right_src": srcs[2 * i + 1],
                "left_n": ln,
                "right_n": rn,
                "answer": sym,
            }
            sig = _item_signature(item)
            page_seen.add(sig)
            seen_all.add(sig)
            page.items.append(item)

    elif kind == "match_num":
        rows = _row_count_for_grade_and_diff(cfg, grade_tag, default_even=4, default_odd=4, variant_index=variant_index, rng=rng)
        srcs = pick_unique_sources(rows, rng, pool)
        pool_nums = list(range(low, max(high, low + rows + 4) + 1))
        true_nums = rng.sample(pool_nums, min(rows, len(pool_nums)))
        while len(true_nums) < rows:
            true_nums.append(rng.randint(low, high))
        right_nums = list(true_nums)
        while len(right_nums) > 1 and right_nums == true_nums:
            rng.shuffle(right_nums)
        page.extra = {"right_nums": right_nums}
        for i in range(rows):
            item = {
                "idx": i + 1,
                "src": srcs[i],
                "count": true_nums[i],
                "answer": str(true_nums[i]),
            }
            sig = _item_signature(item)
            page_seen.add(sig)
            seen_all.add(sig)
            page.items.append(item)

    elif kind in ("pick_max", "pick_min"):
        rows = _row_count_for_grade_and_diff(cfg, grade_tag, default_even=4, default_odd=4, variant_index=variant_index, rng=rng)
        srcs = pick_unique_sources(rows * 2, rng, pool)
        for i in range(rows):
            a, b = rng.sample(range(low, max(high, low + 5) + 1), 2)
            for _ in range(30):
                t_pair = rng.sample(range(low, max(high, low + 5) + 1), 2)
                ans_t = str(max(t_pair[0], t_pair[1]) if kind == "pick_max" else min(t_pair[0], t_pair[1]))
                cand = {
                    "idx": i + 1,
                    "ask_max": kind == "pick_max",
                    "left_src": srcs[2 * i],
                    "right_src": srcs[2 * i + 1],
                    "left_n": t_pair[0],
                    "right_n": t_pair[1],
                    "answer": ans_t,
                }
                sig = _item_signature(cand)
                if sig not in page_seen and sig not in seen_all:
                    a, b = t_pair[0], t_pair[1]
                    break
            ans = max(a, b) if kind == "pick_max" else min(a, b)
            item = {
                "idx": i + 1,
                "ask_max": kind == "pick_max",
                "left_src": srcs[2 * i],
                "right_src": srcs[2 * i + 1],
                "left_n": a,
                "right_n": b,
                "answer": str(ans),
            }
            sig = _item_signature(item)
            page_seen.add(sig)
            seen_all.add(sig)
            page.items.append(item)

    elif kind in ("add_row", "sub_row", "double_add"):
        max_sum = (
            5 if grade_tag == "Pre-K"
            else (10 if grade_tag == "Kindergarten"
            else min(30, int(round(GRADE_LEVELS[cfg.grade_level]["max_add"] * DIFFICULTY_PROFILES.get(cfg.difficulty, DIFFICULTY_PROFILES["Medium"])["scale"]))))
        )
        num_q = 8 if cfg.difficulty == "Easy" else (10 if cfg.difficulty == "Medium" else 12)
        srcs = pick_unique_sources(num_q, rng, pool)
        for i in range(num_q):
            item: dict = {}
            for _ in range(35):
                if kind == "sub_row":
                    total = rng.randint(3, max(4, max_sum))
                    take = rng.randint(1, max(1, total - 1))
                    item = {
                        "idx": i + 1,
                        "src": srcs[i],
                        "op_sym": "-",
                        "left_n": total,
                        "right_n": take,
                        "answer": str(total - take),
                    }
                elif kind == "double_add":
                    half_cap = max(2, max_sum // 2)
                    a = rng.randint(1, half_cap)
                    item = {
                        "idx": i + 1,
                        "src": srcs[i],
                        "op_sym": "+",
                        "left_n": a,
                        "right_n": a,
                        "answer": str(a * 2),
                    }
                else:
                    a = rng.randint(1, max(1, max_sum - 1))
                    b = rng.randint(1, max(1, max_sum - a))
                    item = {
                        "idx": i + 1,
                        "src": srcs[i],
                        "op_sym": "+",
                        "left_n": a,
                        "right_n": b,
                        "answer": str(a + b),
                    }
                sig = _item_signature(item)
                if sig not in page_seen and sig not in seen_all:
                    break
            sig = _item_signature(item)
            page_seen.add(sig)
            seen_all.add(sig)
            page.items.append(item)

    elif kind == "pattern_abc":
        rows = _row_count_for_grade_and_diff(cfg, grade_tag, default_even=4, default_odd=4, variant_index=variant_index, rng=rng)
        srcs = pick_unique_sources(rows * 3, rng, pool)
        labels = ["A", "B", "C"]
        for i in range(rows):
            a, b, c_dist = srcs[3 * i], srcs[3 * i + 1], srcs[3 * i + 2]
            ptype = rng.randrange(3) if grade_tag not in ("Pre-K", "Kindergarten") else rng.randrange(2)
            if ptype == 0:
                seq, correct = [a, b, a, b], a
            elif ptype == 1:
                seq, correct = [a, a, b, a], a
            else:
                seq, correct = [a, b, b, a], b
            choices = [a, b, c_dist]
            rng.shuffle(choices)
            c_idx = choices.index(correct)
            item = {
                "idx": i + 1,
                "seq": seq,
                "choices": choices,
                "correct_idx": c_idx,
                "answer": f"{labels[c_idx]} ({_clean_label(correct[0])[:8]})",
            }
            sig = _item_signature(item)
            page_seen.add(sig)
            seen_all.add(sig)
            page.items.append(item)

    else:
        rows = 8 if cfg.difficulty == "Easy" else (10 if cfg.difficulty == "Medium" else 12)
        srcs = pick_unique_sources(rows, rng, pool)
        combined_used = page_seen | seen_all
        for i in range(rows):
            item = _build_expr_item(
                kind,
                i + 1,
                srcs[i],
                low,
                high,
                grade_tag,
                cfg.difficulty,
                rng,
                used_sigs=combined_used,
            )
            sig = _item_signature(item)
            page_seen.add(sig)
            seen_all.add(sig)
            page.items.append(item)

    return page


def deduplicate_packet_items(
    pages: list[PageData],
    cfg: WorksheetConfig,
    categories_map: dict[str, list[Path]],
    rng: random.Random | None = None,
) -> list[PageData]:
    work_rng = rng if rng is not None else random.Random(cfg.seed + 777)
    pool = get_pool_for_categories(categories_map, cfg.selected_categories)
    grade_tag = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])["grade_tag"]
    low, high = _number_range(cfg, grade_tag)
    global_seen: set[str] = set()

    for p in pages:
        page_seen: set[str] = set()
        for idx, item in enumerate(p.items):
            sig = _item_signature(item)
            if sig in page_seen or sig in global_seen:
                kind = item.get("kind", p.format_kind)
                if kind in ("add_row", "sub_row", "double_add"):
                    op_s = item.get("op_sym", "-" if kind == "sub_row" else "+")
                    for _ in range(40):
                        a_n = work_rng.randint(low, max(low + 3, high))
                        b_n = work_rng.randint(1, max(2, high // 2 + 2))
                        if op_s == "-":
                            hi_n = max(a_n + 1, b_n + 1)
                            lo_n = min(a_n, b_n)
                            if hi_n == lo_n:
                                hi_n += 1
                            item["left_n"] = hi_n
                            item["right_n"] = lo_n
                            item["answer"] = str(hi_n - lo_n)
                        elif kind == "double_add":
                            item["left_n"] = a_n
                            item["right_n"] = a_n
                            item["answer"] = str(a_n * 2)
                        else:
                            item["left_n"] = a_n
                            item["right_n"] = b_n
                            item["answer"] = str(a_n + b_n)
                        new_sig = _item_signature(item)
                        if new_sig not in page_seen and new_sig not in global_seen:
                            sig = new_sig
                            break
                elif kind in ("compare_sym", "pick_max", "pick_min"):
                    for _ in range(40):
                        a_n = work_rng.randint(low, max(low + 4, high + 2))
                        b_n = work_rng.randint(low, max(low + 4, high + 2))
                        if kind != "compare_sym" and a_n == b_n:
                            b_n = a_n + 1
                        item["left_n"] = a_n
                        item["right_n"] = b_n
                        if kind == "compare_sym":
                            item["answer"] = ">" if a_n > b_n else ("<" if a_n < b_n else "=")
                        elif kind == "pick_max":
                            item["answer"] = str(max(a_n, b_n))
                        else:
                            item["answer"] = str(min(a_n, b_n))
                        new_sig = _item_signature(item)
                        if new_sig not in page_seen and new_sig not in global_seen:
                            sig = new_sig
                            break
                elif kind in ("count_box", "match_num"):
                    for _ in range(40):
                        c_n = work_rng.randint(low, max(low + 4, high + 3))
                        item["count"] = c_n
                        item["answer"] = str(c_n)
                        new_sig = _item_signature(item)
                        if new_sig not in page_seen and new_sig not in global_seen:
                            sig = new_sig
                            break
                    if kind == "match_num":
                        r_nums = [it.get("count", 1) for it in p.items]
                        work_rng.shuffle(r_nums)
                        p.extra["right_nums"] = r_nums
                else:
                    src = item.get("src") or pick_unique_sources(1, work_rng, pool)[0]
                    replacement = _build_expr_item(
                        kind,
                        item.get("idx", idx + 1),
                        src,
                        low,
                        high,
                        grade_tag,
                        cfg.difficulty,
                        work_rng,
                        used_sigs=page_seen | global_seen,
                    )
                    item.update(replacement)
                    sig = _item_signature(item)

            page_seen.add(sig)
            global_seen.add(sig)

    return pages


def generate_packet_data(cfg: WorksheetConfig, categories_map: dict[str, list[Path]]) -> list[PageData]:
    rng = random.Random(cfg.seed)
    pool = get_pool_for_categories(categories_map, cfg.selected_categories)
    grade_map = get_topics_for_grade(cfg.grade_level)
    valid_grade_keys = list(grade_map.keys())
    active_topics = [t for t in cfg.selected_topics if t in grade_map] or valid_grade_keys
    total_pages = max(1, min(100, int(cfg.total_pages)))

    topic_seq: list[tuple[str, int]] = []
    topic_counts: dict[str, int] = {}

    if len(active_topics) == 1:
        only_t = active_topics[0]
        for idx in range(total_pages):
            topic_seq.append((only_t, idx))
    elif cfg.topic_order_mode == "Grouped by Topic":
        per_topic = max(1, total_pages // len(active_topics))
        for t in active_topics:
            for v_i in range(per_topic):
                topic_seq.append((t, v_i))
        while len(topic_seq) < total_pages:
            t_next = rng.choice(active_topics)
            v_next = topic_counts.get(t_next, 0)
            topic_seq.append((t_next, v_next))
            topic_counts[t_next] = v_next + 1
        topic_seq = topic_seq[:total_pages]
    else:
        for idx in range(total_pages):
            t_pick = active_topics[idx % len(active_topics)]
            v_pick = topic_counts.get(t_pick, 0)
            topic_seq.append((t_pick, v_pick))
            topic_counts[t_pick] = v_pick + 1
        rng.shuffle(topic_seq)

    global_seen: set[str] = set()
    sec_topics = [] if len(active_topics) == 1 else active_topics
    pages = [
        generate_single_page_data(
            p_idx + 1,
            topic_seq[p_idx][0],
            cfg,
            pool,
            rng,
            variant_index=topic_seq[p_idx][1],
            secondary_topics=[t for t in sec_topics if t != topic_seq[p_idx][0]],
            global_seen=global_seen,
        )
        for p_idx in range(total_pages)
    ]
    return deduplicate_packet_items(pages, cfg, categories_map, rng=rng)


def rebind_page_to_categories(
    page: PageData,
    categories_map: dict[str, list[Path]],
    selected_categories: list[str],
    seed_salt: int = 0,
) -> PageData:
    updated = copy.deepcopy(page)
    pool = get_pool_for_categories(categories_map, selected_categories)
    rng = random.Random(updated.page_num * 97 + seed_salt)
    updated.badge_src = pick_unique_sources(1, rng, pool)[0]
    kind = updated.format_kind

    if kind in ("count_box", "match_num"):
        srcs = pick_unique_sources(len(updated.items), rng, pool)
        for idx, it in enumerate(updated.items):
            it["src"] = srcs[idx]
    elif kind == "sub_row":
        srcs = pick_unique_sources(len(updated.items), rng, pool)
        for idx, it in enumerate(updated.items):
            it["left_src"] = srcs[idx]
            it["right_src"] = srcs[idx]
    elif kind in ("compare_sym", "pick_max", "pick_min", "add_row", "double_add"):
        srcs = pick_unique_sources(len(updated.items) * 2, rng, pool)
        for idx, it in enumerate(updated.items):
            it["left_src"] = srcs[2 * idx]
            it["right_src"] = srcs[2 * idx + 1]
    elif kind == "pattern_abc":
        srcs = pick_unique_sources(len(updated.items) * 3, rng, pool)
        labels = ["A", "B", "C"]
        for idx, it in enumerate(updated.items):
            a, b, c_dist = srcs[3 * idx], srcs[3 * idx + 1], srcs[3 * idx + 2]
            ptype = rng.randrange(3)
            if ptype == 0:
                seq, correct = [a, b, a, b], a
            elif ptype == 1:
                seq, correct = [a, a, b, a], a
            else:
                seq, correct = [a, b, b, a], b
            choices = [a, b, c_dist]
            rng.shuffle(choices)
            c_idx = choices.index(correct)
            it["seq"] = seq
            it["choices"] = choices
            it["correct_idx"] = c_idx
            it["answer"] = f"{labels[c_idx]} ({_clean_label(correct[0])[:8]})"
    else:
        srcs = pick_unique_sources(len(updated.items), rng, pool)
        for idx, it in enumerate(updated.items):
            it["src"] = srcs[idx]

    return updated


def apply_real_patch_to_pages(
    pages: list[PageData],
    page_num: int,
    item_num: int,
    action_type: str,
    custom_text: str,
    num_a: int | None,
    num_b: int | None,
    cfg: WorksheetConfig,
    categories_map: dict[str, list[Path]],
) -> tuple[list[PageData], str]:
    updated = copy.deepcopy(pages)
    if page_num < 1 or page_num > len(updated):
        return updated, f"ไม่พบหน้าที่ {page_num}"

    target_page = updated[page_num - 1]
    pool = get_pool_for_categories(categories_map, cfg.selected_categories)
    rng = random.Random(random.randint(1000, 9999999))

    if action_type == "เปลี่ยนหัวข้อหน้านี้ (Title)":
        if custom_text.strip():
            target_page.title = custom_text.strip()
            return updated, f"แก้สำเร็จแล้ว — เปลี่ยนหัวข้อหน้า {page_num} เป็น '{target_page.title}' แล้ว"

    if action_type == "เปลี่ยนคำสั่งหน้านี้ (Instruction)":
        if custom_text.strip():
            target_page.instruction = custom_text.strip()
            return updated, f"แก้สำเร็จแล้ว — เปลี่ยนคำสั่งหน้า {page_num} แล้ว"

    if action_type == "สุ่มหน้านี้ใหม่ทั้งหมด (Regenerate Page)":
        existing_sigs: set[str] = set()
        for p_idx, p_obj in enumerate(updated):
            if p_idx != (page_num - 1):
                for it_obj in p_obj.items:
                    existing_sigs.add(_item_signature(it_obj))
        new_p = generate_single_page_data(
            page_num,
            target_page.topic,
            cfg,
            pool,
            rng,
            variant_index=rng.randint(1, 500),
            global_seen=existing_sigs,
        )
        updated[page_num - 1] = new_p
        return updated, f"แก้สำเร็จแล้ว — เปลี่ยนโจทย์หน้า {page_num} ใหม่ทั้งหน้าแล้ว"

    if item_num < 1 or item_num > len(target_page.items):
        return updated, f"หน้า {page_num} มีทั้งหมด {len(target_page.items)} ข้อ กรุณาระบุข้อ 1-{len(target_page.items)}"

    item = target_page.items[item_num - 1]
    kind = item.get("kind", target_page.format_kind)

    if "แก้โจทย์ซ้ำ" in action_type or "Duplicate" in action_type:
        used_other_sigs: set[str] = set()
        for p_idx, p_obj in enumerate(updated):
            for i_idx, it_obj in enumerate(p_obj.items):
                if not (p_idx == (page_num - 1) and i_idx == (item_num - 1)):
                    used_other_sigs.add(_item_signature(it_obj))

        grade_tag = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])["grade_tag"]
        low, high = _number_range(cfg, grade_tag)

        for _ in range(60):
            if kind in ("add_row", "sub_row", "double_add"):
                op_s = item.get("op_sym", "-" if kind == "sub_row" else "+")
                a_new = rng.randint(low, max(low + 4, high + 3))
                b_new = rng.randint(1, max(3, high // 2 + 3))
                if op_s == "-":
                    hi_n = max(a_new + 1, b_new + 1)
                    lo_n = min(a_new, b_new)
                    if hi_n == lo_n:
                        hi_n += 1
                    item["left_n"] = hi_n
                    item["right_n"] = lo_n
                    item["answer"] = str(hi_n - lo_n)
                elif kind == "double_add":
                    item["left_n"] = a_new
                    item["right_n"] = a_new
                    item["answer"] = str(a_new * 2)
                else:
                    item["left_n"] = a_new
                    item["right_n"] = b_new
                    item["answer"] = str(a_new + b_new)
            elif kind in ("compare_sym", "pick_max", "pick_min"):
                a_new = rng.randint(low, max(low + 5, high + 3))
                b_new = rng.randint(low, max(low + 5, high + 3))
                if kind != "compare_sym" and a_new == b_new:
                    b_new = a_new + 1
                item["left_n"] = a_new
                item["right_n"] = b_new
                if kind == "compare_sym":
                    item["answer"] = ">" if a_new > b_new else ("<" if a_new < b_new else "=")
                elif kind == "pick_max":
                    item["answer"] = str(max(a_new, b_new))
                else:
                    item["answer"] = str(min(a_new, b_new))
            elif kind in ("count_box", "match_num"):
                c_new = rng.randint(low, max(low + 5, high + 4))
                item["count"] = c_new
                item["answer"] = str(c_new)
                if kind == "match_num":
                    r_nums = [it.get("count", 1) for it in target_page.items]
                    rng.shuffle(r_nums)
                    target_page.extra["right_nums"] = r_nums
            else:
                src = item.get("src") or pick_unique_sources(1, rng, pool)[0]
                fresh = _build_expr_item(
                    kind,
                    item.get("idx", item_num),
                    src,
                    low,
                    high,
                    grade_tag,
                    cfg.difficulty,
                    rng,
                    used_sigs=used_other_sigs,
                )
                item.update(fresh)

            if _item_signature(item) not in used_other_sigs:
                break

        return updated, f"แก้สำเร็จแล้ว — เปลี่ยนโจทย์ใหม่หน้า {page_num} ข้อ {item_num} เรียบร้อยแล้ว"

    if action_type == "สุ่มรูปภาพข้อนี้ใหม่ (Change Picture)":
        new_srcs = pick_unique_sources(3, rng, pool)
        if kind == "sub_row":
            item["left_src"] = new_srcs[0]
            item["right_src"] = new_srcs[0]
        else:
            if "src" in item:
                item["src"] = new_srcs[0]
            if "left_src" in item:
                item["left_src"] = new_srcs[0]
            if "right_src" in item:
                item["right_src"] = new_srcs[1]
        if kind == "pattern_abc":
            a, b, c_dist = new_srcs[0], new_srcs[1], new_srcs[2]
            item["seq"] = [a, b, a, b]
            choices = [a, b, c_dist]
            rng.shuffle(choices)
            c_idx = choices.index(a)
            item["choices"] = choices
            item["correct_idx"] = c_idx
            item["answer"] = f"{['A', 'B', 'C'][c_idx]} ({_clean_label(a[0])[:8]})"
        return updated, f"แก้สำเร็จแล้ว — เปลี่ยนรูปภาพหน้า {page_num} ข้อ {item_num} แล้ว"

    a_val = max(1, min(30, int(num_a or 1)))
    b_val = max(1, min(30, int(num_b or 1)))

    if kind in ("count_box", "match_num"):
        item["count"] = a_val
        item["answer"] = str(a_val)
        if kind == "match_num":
            target_page.extra["right_nums"] = [it["count"] for it in target_page.items]
            rng.shuffle(target_page.extra["right_nums"])
        return updated, f"แก้สำเร็จแล้ว — แก้จำนวนหน้า {page_num} ข้อ {item_num} เป็น {a_val} แล้ว"

    if kind == "compare_sym":
        item["left_n"] = a_val
        item["right_n"] = b_val
        item["answer"] = ">" if a_val > b_val else ("<" if a_val < b_val else "=")
        return updated, f"แก้สำเร็จแล้ว — แก้ข้อเปรียบเทียบหน้า {page_num} ข้อ {item_num} เป็น {a_val} กับ {b_val} ({item['answer']}) แล้ว"

    if kind in ("pick_max", "pick_min"):
        if a_val == b_val:
            b_val = a_val + 1 if a_val < 30 else a_val - 1
        item["left_n"] = a_val
        item["right_n"] = b_val
        ask_max = item.get("ask_max", target_page.extra.get("ask_max", kind == "pick_max"))
        item["answer"] = str(max(a_val, b_val) if ask_max else min(a_val, b_val))
        return updated, f"แก้สำเร็จแล้ว — แก้หน้า {page_num} ข้อ {item_num} เป็น {a_val} กับ {b_val} (คำตอบ {item['answer']}) แล้ว"

    if kind in ("add_row", "sub_row", "double_add"):
        op_s = item.get("op_sym", "-" if kind == "sub_row" else "+")
        if op_s == "-":
            if a_val <= b_val:
                a_val = b_val + 1
            item["left_n"] = a_val
            item["right_n"] = b_val
            item["answer"] = str(a_val - b_val)
            return updated, f"แก้สำเร็จแล้ว — แก้โจทย์ลบหน้า {page_num} ข้อ {item_num} เป็น {a_val} - {b_val} = {a_val - b_val} แล้ว"
        item["left_n"] = a_val
        item["right_n"] = b_val
        item["answer"] = str(a_val + b_val)
        return updated, f"แก้สำเร็จแล้ว — แก้โจทย์บวกหน้า {page_num} ข้อ {item_num} เป็น {a_val} + {b_val} = {a_val + b_val} แล้ว"

    item["answer"] = str(a_val)
    return updated, f"แก้สำเร็จแล้ว — อัปเดตหน้า {page_num} ข้อ {item_num} เรียบร้อยแล้ว"


def _get_cached_reader(path_str: str):
    if path_str in _READER_CACHE:
        return _READER_CACHE[path_str]
    p = Path(path_str)
    if not p.exists():
        _READER_CACHE[path_str] = None
        return None
    try:
        reader = ImageReader(str(p))
        iw, ih = reader.getSize()
        if iw <= 0 or ih <= 0:
            _READER_CACHE[path_str] = None
            return None
        entry = (reader, (float(iw), float(ih)))
        _READER_CACHE[path_str] = entry
        return entry
    except Exception:
        _READER_CACHE[path_str] = None
        return None


def draw_fallback_animal(c: canvas.Canvas, x: float, y: float, w: float, h: float):
    c.saveState()
    c.setStrokeColor(colors.HexColor("#1E293B"))
    c.setFillColor(colors.HexColor("#E0F2FE"))
    c.setLineWidth(1.2)
    cx, cy = x + w / 2.0, y + h / 2.0
    r = min(w, h) * 0.34
    c.circle(cx, cy, r * 0.82, stroke=1, fill=1)
    c.circle(cx - r * 0.62, cy + r * 0.62, r * 0.25, stroke=1, fill=1)
    c.circle(cx + r * 0.62, cy + r * 0.62, r * 0.25, stroke=1, fill=1)
    c.restoreState()


def draw_animal_image(
    c: canvas.Canvas,
    src: tuple[str, str | None],
    x: float,
    y: float,
    w: float,
    h: float,
    max_dim: float | None = None,
):
    if w <= 3 or h <= 3:
        return
    eff_w = min(w, max_dim) if max_dim is not None else w
    eff_h = min(h, max_dim) if max_dim is not None else h
    ox = x + (w - eff_w) / 2.0
    oy = y + (h - eff_h) / 2.0

    _, path_str = src
    if not path_str:
        draw_fallback_animal(c, ox, oy, eff_w, eff_h)
        return
    cached = _get_cached_reader(path_str)
    if cached is None:
        draw_fallback_animal(c, ox, oy, eff_w, eff_h)
        return
    reader, (iw, ih) = cached
    pad_x = max(1.0, eff_w * 0.05)
    pad_y = max(1.0, eff_h * 0.05)
    avail_w = max(2.0, eff_w - 2 * pad_x)
    avail_h = max(2.0, eff_h - 2 * pad_y)
    scale = min(avail_w / iw, avail_h / ih)
    dw = max(2.0, iw * scale)
    dh = max(2.0, ih * scale)
    dx = ox + (eff_w - dw) / 2.0
    dy = oy + (eff_h - dh) / 2.0

    c.saveState()
    clip = c.beginPath()
    clip.rect(x, y, w, h)
    c.clipPath(clip, stroke=0)
    c.drawImage(
        reader,
        dx,
        dy,
        width=dw,
        height=dh,
        mask="auto",
        preserveAspectRatio=True,
    )
    c.restoreState()


def _cluster_grid_dims(count: int, w: float, h: float) -> tuple[int, int]:
    if count <= 1:
        return (1, 1)
    if count == 2:
        return (1, 2) if w >= h * 1.15 else (2, 1)
    if count <= 4:
        return (2, 2)
    if count <= 6:
        return (2, 3) if w >= h * 0.95 else (3, 2)
    if count <= 9:
        return (3, 3)
    if count <= 12:
        return (3, 4) if w >= h * 0.95 else (4, 3)
    if count <= 15:
        return (3, 5) if w >= h * 1.1 else (5, 3)
    if count <= 20:
        return (4, 5) if w >= h * 0.9 else (5, 4)
    return (5, 6)


def draw_animal_cluster(
    c: canvas.Canvas,
    src: tuple[str, str | None],
    x: float,
    y: float,
    w: float,
    h: float,
    count: int,
    jitter_seed: int = 0,
):
    if count <= 0 or w <= 4 or h <= 4:
        return

    c.saveState()
    clip_path = c.beginPath()
    clip_path.rect(x, y, w, h)
    c.clipPath(clip_path, stroke=0)

    rows, cols = _cluster_grid_dims(count, w, h)
    rows = max(rows, math.ceil(count / cols))

    gap_x = min(4.0, max(1.0, w * 0.02))
    gap_y = min(4.0, max(1.0, h * 0.025))
    slot_w = max(2.0, (w - gap_x * (cols - 1)) / cols)
    slot_h = max(2.0, (h - gap_y * (rows - 1)) / rows)
    max_single_dim = min(slot_w, slot_h, 76.0 if count == 1 else 62.0)

    for idx in range(count):
        r, col = divmod(idx, cols)
        items_in_row = min(cols, count - r * cols)
        row_w = items_in_row * slot_w + max(0, items_in_row - 1) * gap_x
        row_x = x + (w - row_w) / 2.0
        ix = row_x + col * (slot_w + gap_x)
        iy = y + h - (r + 1) * slot_h - r * gap_y
        draw_animal_image(c, src, ix, iy, slot_w, slot_h, max_dim=max_single_dim)

    _ = jitter_seed
    c.restoreState()


def draw_answer_box(
    c: canvas.Canvas,
    bx: float,
    by: float,
    bw: float,
    bh: float,
    accent: colors.Color,
    hint: str = "",
    overlay_answer: str | None = None,
    font_size_override: float | None = None,
):
    c.saveState()
    is_ans = overlay_answer is not None
    c.setStrokeColor(colors.HexColor("#DC2626") if is_ans else accent)
    c.setFillColor(colors.HexColor("#FEF2F2") if is_ans else colors.white)
    c.setLineWidth(2.2 if is_ans else 1.6)
    if not is_ans:
        c.setDash([4, 2.5])
    c.roundRect(bx, by, bw, bh, radius=6, stroke=1, fill=1)
    c.setDash([])

    if hint and not is_ans:
        c.setFillColor(colors.HexColor("#475569"))
        c.setFont("Helvetica-Bold", 7.0)
        c.drawCentredString(bx + bw / 2.0, by + bh + 2.0, hint)

    if is_ans:
        c.setFillColor(colors.HexColor("#DC2626"))
        ans_text = str(overlay_answer)
        if font_size_override is not None:
            font_sz = font_size_override
        else:
            font_sz = 14.0 if len(ans_text) <= 2 else (10.5 if len(ans_text) <= 6 else 8.0)
        c.setFont("Helvetica-Bold", font_sz)
        c.drawCentredString(bx + bw / 2.0, by + bh / 2.0 - font_sz * 0.35, ans_text)
    c.restoreState()


def _resolve_frame_mode(page: PageData, frame_style: str) -> int:
    fixed = FRAME_OPTIONS.get(frame_style, -1)
    if fixed >= 0:
        return fixed
    return page.layout_id % len(FRAME_OPTIONS)


def draw_page_chrome(
    c: canvas.Canvas,
    font_name: str,
    page_w: float,
    page_h: float,
    page: PageData,
    total_pages: int,
    cfg: WorksheetConfig,
    is_answer_overlay: bool = False,
):
    accent = colors.HexColor("#DC2626") if is_answer_overlay else colors.HexColor(page.accent_hex)
    tint = colors.HexColor("#FEF2F2") if is_answer_overlay else colors.HexColor(page.tint_hex)
    margin_x = 0.36 * inch
    margin_top = 0.30 * inch
    margin_bottom = 0.42 * inch
    content_w = page_w - 2 * margin_x

    c.saveState()
    mode = _resolve_frame_mode(page, cfg.frame_style)
    c.setStrokeColor(accent)
    frame_bottom = 20.0
    frame_h = page_h - 32.0
    fx, fy, fw = 14.0, frame_bottom, page_w - 28.0

    if mode == 0:
        c.setLineWidth(2.0)
        c.roundRect(fx, fy, fw, frame_h, radius=12, stroke=1, fill=0)
    elif mode == 1:
        c.setLineWidth(1.6)
        c.rect(fx, fy, fw, frame_h, stroke=1, fill=0)
        c.setDash([5, 3])
        c.rect(fx + 4.5, fy + 4.5, fw - 9, frame_h - 9, stroke=1, fill=0)
    elif mode == 2:
        c.setLineWidth(2.2)
        c.roundRect(fx + 2, fy, fw - 4, frame_h, radius=16, stroke=1, fill=0)
    elif mode == 3:
        c.setFillColor(accent)
        c.rect(fx, page_h - 18, fw, 6, stroke=1, fill=1)
        c.rect(fx, fy, fw, 6, stroke=1, fill=1)
        c.setLineWidth(1.1)
        c.line(fx, fy + 6, fx, page_h - 18)
        c.line(fx + fw, fy + 6, fx + fw, page_h - 18)
    elif mode == 4:
        c.setLineWidth(2.0)
        c.roundRect(fx, fy, fw, frame_h, radius=10, stroke=1, fill=0)
        c.setFillColor(accent)
        for corner_x, corner_y in [
            (fx, fy + frame_h),
            (fx + fw, fy + frame_h),
            (fx, fy),
            (fx + fw, fy),
        ]:
            c.circle(corner_x, corner_y, 5.5, stroke=1, fill=1)
    elif mode == 5:
        c.setLineWidth(1.8)
        c.roundRect(fx, fy, fw, frame_h, radius=14, stroke=1, fill=0)
        c.setDash([2.5, 4.5])
        c.setLineWidth(2.4)
        c.roundRect(fx + 5, fy + 5, fw - 10, frame_h - 10, radius=11, stroke=1, fill=0)
    elif mode == 6:
        c.setLineWidth(1.5)
        c.rect(fx, fy, fw, frame_h, stroke=1, fill=0)
        c.setDash([7, 4])
        c.line(fx + 6, fy + 6, fx + fw - 6, fy + 6)
        c.line(fx + 6, fy + frame_h - 6, fx + fw - 6, fy + frame_h - 6)
        c.line(fx + 6, fy + 6, fx + 6, fy + frame_h - 6)
        c.line(fx + fw - 6, fy + 6, fx + fw - 6, fy + frame_h - 6)
    elif mode == 7:
        c.setLineWidth(1.8)
        c.roundRect(fx, fy, fw, frame_h, radius=8, stroke=1, fill=0)
        c.setFillColor(accent)
        step_x = 26.0
        cur = fx + 12.0
        while cur < fx + fw - 10.0:
            c.circle(cur, fy + frame_h - 3.0, 2.0, stroke=0, fill=1)
            c.circle(cur, fy + 3.0, 2.0, stroke=0, fill=1)
            cur += step_x
    else:
        c.setLineWidth(2.2)
        c.setDash([1.5, 5.0])
        c.roundRect(fx, fy, fw, frame_h, radius=14, stroke=1, fill=0)
        c.setDash([])
        c.setLineWidth(1.0)
        c.roundRect(fx + 4.0, fy + 4.0, fw - 8.0, frame_h - 8.0, radius=11, stroke=1, fill=0)
    c.restoreState()

    header_h = 52.0
    hy = page_h - margin_top
    c.saveState()
    c.setStrokeColor(accent)
    c.setFillColor(tint)
    c.setLineWidth(1.2)
    c.roundRect(margin_x, hy - header_h, content_w, header_h, radius=8, stroke=1, fill=1)

    if is_answer_overlay:
        display_title = f"[ANSWER KEY — Page {page.page_num}] {page.title}"
        title_font_sz = 12.5 if len(display_title) > 54 else 14.0
    else:
        display_title = page.title
        title_font_sz = 14.5 if len(display_title) > 42 else 16.5

    c.setFillColor(accent)
    c.setFont(font_name, title_font_sz)
    c.drawCentredString(margin_x + content_w / 2.0, hy - 21, display_title)

    c.setFillColor(colors.HexColor("#1E293B"))
    c.setFont("Helvetica-Bold" if is_answer_overlay else "Helvetica", 9.0)
    sub_line = (
        f"Answer Key for Worksheet Page {page.page_num} of {total_pages}  •  {cfg.grade_level}"
        if is_answer_overlay
        else "Name: _____________________________     Date: ___________________"
    )
    c.drawCentredString(margin_x + content_w / 2.0, hy - header_h + 9, sub_line)
    c.restoreState()

    inst_h = 24.0
    iy = hy - header_h - 5.0
    c.saveState()
    c.setStrokeColor(accent)
    c.setFillColor(colors.white)
    c.setLineWidth(1.0)
    c.roundRect(margin_x, iy - inst_h, content_w, inst_h, radius=6, stroke=1, fill=1)
    draw_animal_image(c, page.badge_src, margin_x + 6, iy - inst_h + 2, inst_h - 4, inst_h - 4, max_dim=inst_h - 4)
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 8.8)
    c.drawString(margin_x + inst_h + 4, iy - inst_h / 2.0 - 3.0, page.instruction)
    c.restoreState()

    c.saveState()
    c.setFillColor(colors.HexColor("#DC2626") if is_answer_overlay else colors.HexColor("#475569"))
    c.setFont("Helvetica-Bold" if is_answer_overlay else "Helvetica", 8.5)
    footer_str = (
        f"ANSWER KEY — Page {page.page_num} of {total_pages}  •  {cfg.grade_level}  •  {cfg.difficulty}"
        if is_answer_overlay
        else f"Page {page.page_num} of {total_pages}  •  {cfg.grade_level}  •  {cfg.difficulty}"
    )
    c.drawCentredString(page_w / 2.0, 9.0, footer_str)
    c.restoreState()

    body_top = iy - inst_h - 6.0
    body_h = body_top - margin_bottom
    return margin_x, body_top, content_w, body_h


def render_page_items(
    c: canvas.Canvas,
    x: float,
    top_y: float,
    w: float,
    h: float,
    page: PageData,
    is_answer_overlay: bool = False,
):
    accent = colors.HexColor(page.accent_hex)
    tint = colors.HexColor(page.tint_hex)
    kind = page.format_kind

    if kind == "count_box":
        rows = page.extra.get("rows", 2)
        cols = page.extra.get("cols", 3)
        box_flip = page.extra.get("box_flip", False)
        gap = 7.0
        cw = (w - gap * (cols - 1)) / cols
        ch = (h - gap * (rows - 1)) / rows
        for idx, item in enumerate(page.items):
            r, col = divmod(idx, cols)
            cx = x + col * (cw + gap)
            cy = top_y - (r + 1) * ch - r * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.3)
            c.roundRect(cx, cy, cw, ch, radius=9, stroke=1, fill=1)

            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 10.5)
            c.drawString(cx + 8, cy + ch - 14, f"{item['idx']}.")

            bw = min(68.0, cw * 0.46)
            bh = min(26.0, max(19.0, ch * 0.16))
            bx = cx + (cw - bw) / 2.0
            ans_reserve = bh + 12.0
            if box_flip and (idx % 2 == 1):
                by = cy + ch - bh - 16.0
                draw_answer_box(c, bx, by, bw, bh, accent, "Answer", overlay_answer=item["answer"] if is_answer_overlay else None)
                img_top = by - 5.0
                img_bot = cy + 5.0
            else:
                by = cy + 5.0
                draw_answer_box(c, bx, by, bw, bh, accent, "Answer", overlay_answer=item["answer"] if is_answer_overlay else None)
                img_top = cy + ch - 16.0
                img_bot = cy + 5.0 + ans_reserve

            img_h = max(18.0, img_top - img_bot)
            draw_animal_cluster(
                c,
                item["src"],
                cx + 6,
                img_bot,
                cw - 12,
                img_h,
                item["count"],
                jitter_seed=page.layout_id + idx,
            )
            c.restoreState()

    elif kind == "compare_sym":
        rows = max(1, len(page.items))
        gap = 6.5
        rh = (h - gap * (rows - 1)) / rows
        for idx, item in enumerate(page.items):
            ry = top_y - (idx + 1) * rh - idx * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.3)
            c.roundRect(x, ry, w, rh, radius=9, stroke=1, fill=1)

            box_sz = min(36.0, max(24.0, rh * 0.34))
            mid_x = x + w / 2.0 - box_sz / 2.0
            mid_y = ry + (rh - box_sz) / 2.0 - 2.0
            draw_answer_box(c, mid_x, mid_y, box_sz, box_sz, accent, "> / < / =", overlay_answer=item["answer"] if is_answer_overlay else None)

            left_x = x + 8
            left_w = max(24.0, (mid_x - 8) - left_x)
            right_x = mid_x + box_sz + 8
            right_w = max(24.0, (x + w - 8) - right_x)
            inner_y = ry + 6
            inner_h = max(18.0, rh - 12)
            draw_animal_cluster(c, item["left_src"], left_x, inner_y, left_w, inner_h, item["left_n"], jitter_seed=page.layout_id + idx * 2)
            draw_animal_cluster(c, item["right_src"], right_x, inner_y, right_w, inner_h, item["right_n"], jitter_seed=page.layout_id + idx * 2 + 1)
            c.restoreState()

    elif kind == "match_num":
        rows = max(1, len(page.items))
        right_nums = page.extra.get("right_nums", [it["count"] for it in page.items])
        gap = 6.5
        rh = (h - gap * (rows - 1)) / rows
        left_w = w * 0.65
        right_w = w * 0.17
        num_box_h = min(50.0, max(32.0, rh * 0.56))
        for idx, item in enumerate(page.items):
            ry = top_y - (idx + 1) * rh - idx * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.2)
            c.roundRect(x, ry, left_w, rh, radius=8, stroke=1, fill=1)
            draw_animal_cluster(c, item["src"], x + 6, ry + 5, left_w - 12, max(18.0, rh - 10), item["count"], jitter_seed=page.layout_id + idx)

            rx = x + w - right_w
            ny = ry + (rh - num_box_h) / 2.0
            c.setFillColor(tint)
            c.roundRect(rx, ny, right_w, num_box_h, radius=8, stroke=1, fill=1)
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 20)
            c.drawCentredString(rx + right_w / 2.0, ny + num_box_h / 2.0 - 7, str(right_nums[idx]))

            left_dot_x = x + left_w + 13
            left_dot_y = ry + rh / 2.0
            c.setFillColor(accent)
            c.circle(left_dot_x, left_dot_y, 4.0, stroke=1, fill=1)

            if is_answer_overlay:
                match_row = right_nums.index(item["count"]) if item["count"] in right_nums else idx
                m_ry = top_y - (match_row + 1) * rh - match_row * gap
                right_dot_x = rx - 13
                right_dot_y = m_ry + rh / 2.0
                c.setStrokeColor(colors.HexColor("#DC2626"))
                c.setLineWidth(2.4)
                c.line(left_dot_x, left_dot_y, right_dot_x, right_dot_y)
                c.setFillColor(colors.HexColor("#DC2626"))
                c.circle(right_dot_x, right_dot_y, 4.5, stroke=1, fill=1)
            else:
                c.circle(rx - 13, ry + rh / 2.0, 4.0, stroke=1, fill=1)
            c.restoreState()

    elif kind in ("pick_max", "pick_min"):
        rows = max(1, len(page.items))
        gap = 6.5
        rh = (h - gap * max(0, rows - 1)) / rows
        for idx, item in enumerate(page.items):
            ry = top_y - (idx + 1) * rh - idx * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.3)
            c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)

            prompt_h = 16.0
            img_bot = ry + prompt_h + 6.0
            img_top = ry + rh - 6.0
            img_h = max(16.0, img_top - img_bot)

            ans_bw = 62.0
            ans_bh = min(26.0, max(18.0, img_h * 0.42))
            ans_bx = x + w - ans_bw - 10.0
            ans_by = img_bot + (img_h - ans_bh) / 2.0
            draw_answer_box(
                c,
                ans_bx,
                ans_by,
                ans_bw,
                ans_bh,
                accent,
                "Answer",
                overlay_answer=item["answer"] if is_answer_overlay else None,
            )

            groups_w = max(44.0, (ans_bx - 14.0) - (x + 10.0))
            half_w = max(18.0, (groups_w - 14.0) / 2.0)

            draw_animal_cluster(c, item["left_src"], x + 10.0, img_bot, half_w, img_h, item["left_n"], jitter_seed=page.layout_id + idx * 2)
            draw_animal_cluster(c, item["right_src"], x + 10.0 + half_w + 14.0, img_bot, half_w, img_h, item["right_n"], jitter_seed=page.layout_id + idx * 2 + 1)

            ask_max = item.get("ask_max", page.extra.get("ask_max", kind == "pick_max"))
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 8.5)
            prompt_txt = (
                f"{item['idx']}. Write GREATER number ({item['left_n']} or {item['right_n']}):"
                if ask_max
                else f"{item['idx']}. Write LESS number ({item['left_n']} or {item['right_n']}):"
            )
            c.drawString(x + 10.0, ry + 5.0, prompt_txt)
            c.restoreState()

    elif kind in ("add_row", "sub_row", "double_add"):
        n_items = len(page.items)
        cols = 2
        rows = max(1, math.ceil(n_items / cols))
        gap_x = 12.0
        gap_y = 7.0
        cw = (w - gap_x * (cols - 1)) / cols
        ch = (h - gap_y * (rows - 1)) / rows

        for idx, item in enumerate(page.items):
            r, col = divmod(idx, cols)
            cx = x + col * (cw + gap_x)
            cy = top_y - (r + 1) * ch - r * gap_y
            op_sym = item.get("op_sym", "-" if kind == "sub_row" else "+")
            left_n = item.get("left_n", 0)
            right_n = item.get("right_n", 0)
            ans_str = str(item.get("answer", ""))

            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if (r + col) % 2 == 0 else tint)
            c.setLineWidth(1.3)
            c.roundRect(cx, cy, cw, ch, radius=9, stroke=1, fill=1)

            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 11.0)
            c.drawString(cx + 10, cy + ch - 15, f"{item['idx']}.")

            num_font_sz = 19.5
            eq_str = f"{left_n} {op_sym} {right_n} ="
            box_w = 56.0
            box_h = min(38.0, max(28.0, ch * 0.50))

            eq_w = c.stringWidth(eq_str, "Helvetica-Bold", num_font_sz)
            total_w = eq_w + 10.0 + box_w
            start_x = cx + max(24.0, (cw - total_w) / 2.0 + 8.0)
            mid_y = cy + ch / 2.0 - 2.0

            c.setFillColor(colors.HexColor("#0F172A"))
            c.setFont("Helvetica-Bold", num_font_sz)
            c.drawString(start_x, mid_y - num_font_sz * 0.34, eq_str)

            bx = start_x + eq_w + 10.0
            by = mid_y - box_h / 2.0
            draw_answer_box(
                c,
                bx,
                by,
                box_w,
                box_h,
                accent,
                "",
                overlay_answer=ans_str if is_answer_overlay else None,
                font_size_override=17.5,
            )
            c.restoreState()

    elif kind == "pattern_abc":
        rows = max(1, len(page.items))
        gap = 6.5
        rh = (h - gap * (rows - 1)) / rows
        for idx, item in enumerate(page.items):
            ry = top_y - (idx + 1) * rh - idx * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.3)
            c.roundRect(x, ry, w, rh, radius=9, stroke=1, fill=1)

            choice_panel_w = w * 0.36
            panel_x = x + w - choice_panel_w - 8
            c.setStrokeColor(accent)
            c.setFillColor(tint)
            c.setLineWidth(1.1)
            c.roundRect(panel_x, ry + 5, choice_panel_w, rh - 10, radius=6, stroke=1, fill=1)
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 7.8)
            c.drawCentredString(panel_x + choice_panel_w / 2.0, ry + rh - 13, "Circle the next picture:")

            seq = item["seq"]
            seq_w = max(24.0, (panel_x - 14) - (x + 8))
            slot_w = max(14.0, (seq_w - 6 * (len(seq) - 1)) / len(seq))
            for s_idx, src in enumerate(seq):
                sx = x + 8 + s_idx * (slot_w + 6)
                draw_animal_image(c, src, sx, ry + 7, slot_w, max(18.0, rh - 14), max_dim=min(slot_w, rh - 14, 58.0))

            choices = item["choices"]
            labels = ["A", "B", "C"]
            correct_idx = item.get("correct_idx", 0)
            ch_w = max(14.0, (choice_panel_w - 22) / 3.0)
            ch_h = max(20.0, rh - 24)
            for c_idx, c_src in enumerate(choices):
                cx = panel_x + 5 + c_idx * (ch_w + 6)
                cy = ry + 7
                is_right = is_answer_overlay and (c_idx == correct_idx)
                c.setStrokeColor(colors.HexColor("#DC2626") if is_right else accent)
                c.setFillColor(colors.HexColor("#FEF2F2") if is_right else colors.white)
                c.setLineWidth(2.2 if is_right else 1.1)
                c.roundRect(cx, cy, ch_w, ch_h, radius=5, stroke=1, fill=1)
                c.setFillColor(colors.HexColor("#DC2626") if is_right else accent)
                c.setFont("Helvetica-Bold", 8.0)
                c.drawString(cx + 3, cy + ch_h - 10, labels[c_idx])
                draw_animal_image(c, c_src, cx + 3, cy + 3, max(10.0, ch_w - 6), max(12.0, ch_h - 13), max_dim=min(ch_w - 6, ch_h - 13, 46.0))
            c.restoreState()

    else:
        n_items = len(page.items)
        cols = 2
        rows = max(1, math.ceil(n_items / cols))
        gap_x = 12.0
        gap_y = 6.5
        cw = (w - gap_x * (cols - 1)) / cols
        ch = (h - gap_y * (rows - 1)) / rows

        for idx, item in enumerate(page.items):
            r, col = divmod(idx, cols)
            cx = x + col * (cw + gap_x)
            cy = top_y - (r + 1) * ch - r * gap_y
            row_kind = item.get("kind", kind)
            tokens = item.get("tokens", [("txt", item.get("expr", "")), ("box", "ans")])
            ans_str = str(item.get("answer", ""))

            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if (r + col) % 2 == 0 else tint)
            c.setLineWidth(1.3)
            c.roundRect(cx, cy, cw, ch, radius=9, stroke=1, fill=1)

            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 11.0)
            c.drawString(cx + 9, cy + ch - 14, f"{item['idx']}.")

            txt_font_sz = 19.5 if row_kind != "even_odd" else 14.0
            box_w = 68.0 if row_kind == "even_odd" else 48.0
            box_h = min(36.0, max(26.0, ch * 0.52))

            avail_start = cx + 24.0
            avail_end = cx + cw - 10.0
            avail_w = max(50.0, avail_end - avail_start)

            total_tok_w = sum(
                (c.stringWidth(t_val, "Helvetica-Bold", txt_font_sz) + 7.0)
                if t_type == "txt"
                else (box_w + 7.0)
                for t_type, t_val in tokens
            )
            if total_tok_w > avail_w:
                txt_font_sz = 16.0 if row_kind != "even_odd" else 12.0
                box_w = 60.0 if row_kind == "even_odd" else 42.0
                total_tok_w = sum(
                    (c.stringWidth(t_val, "Helvetica-Bold", txt_font_sz) + 5.0)
                    if t_type == "txt"
                    else (box_w + 5.0)
                    for t_type, t_val in tokens
                )

            cur_x = avail_start + max(0.0, (avail_w - total_tok_w) / 2.0)
            mid_y = cy + ch / 2.0 - 2.0

            for t_type, t_val in tokens:
                if t_type == "txt":
                    c.setFillColor(colors.HexColor("#0F172A"))
                    c.setFont("Helvetica-Bold", txt_font_sz)
                    c.drawString(cur_x, mid_y - txt_font_sz * 0.34, t_val)
                    cur_x += c.stringWidth(t_val, "Helvetica-Bold", txt_font_sz) + 6.0
                else:
                    by = mid_y - box_h / 2.0
                    draw_answer_box(
                        c,
                        cur_x,
                        by,
                        box_w,
                        box_h,
                        accent,
                        "",
                        overlay_answer=ans_str if is_answer_overlay else None,
                        font_size_override=17.5 if row_kind != "even_odd" else 12.5,
                    )
                    cur_x += box_w + 6.0

            c.restoreState()


def render_pdf_from_pages(
    pages: list[PageData],
    cfg: WorksheetConfig,
    custom_font_path: Path | str | None = None,
    page_subset: list[int] | None = None,
    include_answer_key: bool = False,
) -> bytes:
    font_name = register_display_font(
        font_choice=cfg.font_choice,
        custom_font_path=custom_font_path,
    )
    page_w, page_h = letter
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.setTitle(f"US Math Worksheets - {cfg.grade_level}")

    allowed = set(page_subset) if page_subset else None
    total_count = len(pages)
    selected_pages = [p for p in pages if allowed is None or p.page_num in allowed]

    for p in selected_pages:
        mx, b_top, cw, bh = draw_page_chrome(c, font_name, page_w, page_h, p, total_count, cfg, is_answer_overlay=False)
        render_page_items(c, mx, b_top, cw, bh, p, is_answer_overlay=False)
        c.showPage()

    if include_answer_key and allowed is None:
        for p in selected_pages:
            mx, b_top, cw, bh = draw_page_chrome(c, font_name, page_w, page_h, p, total_count, cfg, is_answer_overlay=True)
            render_page_items(c, mx, b_top, cw, bh, p, is_answer_overlay=True)
            c.showPage()

    c.save()
    return buf.getvalue()


def _draw_outlined_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    font,
    fill: tuple[int, int, int],
    outline: tuple[int, int, int] = (255, 255, 255),
    width: int = 4,
):
    x, y = xy
    step = 2 if width >= 6 else 1
    for dx in range(-width, width + 1, step):
        for dy in range(-width, width + 1, step):
            if dx != 0 or dy != 0:
                draw.text((x + dx, y + dy), text, font=font, fill=outline)
    draw.text((x, y), text, font=font, fill=fill)


def _draw_starburst_polygon(draw: ImageDraw.ImageDraw, cx: int, cy: int, outer_r: int, inner_r: int, points: int, fill, outline, width: int = 5):
    pts: list[tuple[int, int]] = []
    for k in range(points * 2):
        ang = math.radians(k * (180.0 / points) - 90.0)
        rad = outer_r if k % 2 == 0 else inner_r
        pts.append((int(cx + math.cos(ang) * rad), int(cy + math.sin(ang) * rad)))
    draw.polygon(pts, fill=fill, outline=outline)
    if width > 0:
        draw.line(pts + [pts[0]], fill=outline, width=width)


def _collect_real_worksheet_images(pages: list[PageData], categories_map: dict[str, list[Path]], cfg: WorksheetConfig) -> list[Path]:
    found: list[Path] = []
    seen: set[Path] = set()

    def push_src(src_obj):
        if isinstance(src_obj, (list, tuple)) and len(src_obj) >= 2 and src_obj[1]:
            p = Path(str(src_obj[1]))
            if p.exists() and p.is_file():
                rp = p.resolve()
                if rp not in seen:
                    seen.add(rp)
                    found.append(p)

    for p in pages:
        push_src(p.badge_src)
        for it in getattr(p, "items", []):
            if not isinstance(it, dict):
                continue
            push_src(it.get("src"))
            push_src(it.get("left_src"))
            push_src(it.get("right_src"))
            for s in it.get("seq", []) or []:
                push_src(s)
            for ch in it.get("choices", []) or []:
                push_src(ch)

    for pool_p in get_pool_for_categories(categories_map, cfg.selected_categories):
        if len(found) >= 12:
            break
        rp = pool_p.resolve()
        if rp not in seen:
            seen.add(rp)
            found.append(pool_p)

    return found


def _draw_detective_mascot(draw: ImageDraw.ImageDraw, cx: int, cy: int, scale_px: int = 230):
    r = int(scale_px * 0.42)
    fur = (232, 166, 92)
    fur_dark = (182, 114, 52)
    coat = (156, 86, 42)
    cream = (255, 248, 235)
    ink = (30, 35, 42)
    lens_col = (186, 235, 255)

    draw.rounded_rectangle([cx - int(r * 0.72), cy + int(r * 0.45), cx + int(r * 0.72), cy + int(r * 1.65)], radius=24, fill=coat, outline=ink, width=4)
    draw.polygon([(cx - 18, cy + int(r * 0.45)), (cx + 18, cy + int(r * 0.45)), (cx, cy + int(r * 1.15))], fill=cream, outline=ink)

    draw.ellipse([cx - int(r * 1.15), cy - int(r * 0.35), cx - int(r * 0.55), cy + int(r * 0.55)], fill=fur_dark, outline=ink, width=4)
    draw.ellipse([cx + int(r * 0.55), cy - int(r * 0.35), cx + int(r * 1.15), cy + int(r * 0.55)], fill=fur_dark, outline=ink, width=4)

    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fur, outline=ink, width=4)
    draw.ellipse([cx - int(r * 0.42), cy - int(r * 0.1), cx + int(r * 0.42), cy + int(r * 0.65)], fill=cream, outline=ink, width=3)

    draw.ellipse([cx - int(r * 0.45), cy - int(r * 0.35), cx - int(r * 0.15), cy - int(r * 0.05)], fill=ink)
    draw.ellipse([cx + int(r * 0.15), cy - int(r * 0.35), cx + int(r * 0.45), cy - int(r * 0.05)], fill=ink)
    draw.ellipse([cx - 10, cy + 4, cx + 10, cy + 20], fill=ink)

    draw.pieslice([cx - int(r * 0.95), cy - int(r * 1.45), cx + int(r * 0.95), cy - int(r * 0.35)], start=180, end=360, fill=coat, outline=ink, width=4)
    draw.ellipse([cx - int(r * 1.12), cy - int(r * 0.98), cx + int(r * 1.12), cy - int(r * 0.72)], fill=coat, outline=ink, width=3)

    mx, my, mr = cx - int(r * 0.85), cy + int(r * 0.85), int(r * 0.45)
    draw.line([(mx + int(mr * 0.7), my + int(mr * 0.7)), (mx + int(mr * 1.55), my + int(mr * 1.55))], fill=ink, width=9)
    draw.ellipse([mx - mr, my - mr, mx + mr, my + mr], fill=lens_col, outline=ink, width=5)


def _make_vertical_gradient_fast(size_px: int, top_rgb: tuple[int, int, int], bot_rgb: tuple[int, int, int]) -> Image.Image:
    steps = min(size_px, 128)
    strip = Image.new("RGB", (1, steps))
    px = strip.load()
    for y in range(steps):
        t = y / max(1, steps - 1)
        px[0, y] = tuple(max(0, min(255, int(top_rgb[i] * (1.0 - t) + bot_rgb[i] * t))) for i in range(3))
    return strip.resize((size_px, size_px), Image.Resampling.BILINEAR)


def render_square_cover_png(
    cfg: WorksheetConfig,
    pages: list[PageData],
    worksheet_png_pages: list[bytes],
    categories_map: dict[str, list[Path]],
    size_px: int = 1200,
    cover_plan=None,
) -> bytes:
    bg_top = getattr(cover_plan, "bg_top_rgb", None) or (228, 247, 255)
    bg_bot = getattr(cover_plan, "bg_bot_rgb", None) or (208, 239, 255)

    cover = _make_vertical_gradient_fast(size_px, bg_top, bg_bot)
    draw = ImageDraw.Draw(cover)

    dot_col = (180, 224, 246)
    for dx, dy, dr in [(95, 310, 8), (1105, 290, 9), (1125, 650, 7), (75, 760, 8), (620, 1130, 7)]:
        draw.ellipse([dx - dr, dy - dr, dx + dr, dy + dr], fill=dot_col)

    grade_short = GRADE_LEVELS.get(cfg.grade_level, {}).get("grade_tag", cfg.grade_level)
    raw_head = (getattr(cover_plan, "headline", "") or f"{grade_short.upper()} MATH").strip().upper()
    parts = [p.strip() for p in raw_head.split() if p.strip()]
    if len(parts) >= 3:
        top_left_txt = " ".join(parts[:-1])
        top_right_txt = parts[-1]
    elif len(parts) == 2:
        top_left_txt, top_right_txt = parts[0], parts[1]
    else:
        top_left_txt, top_right_txt = raw_head, "PACK"

    font_big_title = _fit_font_to_width(top_left_txt, max_width=680, start_size=118, bold=True)
    font_right_title = _fit_font_to_width(top_right_txt, max_width=430, start_size=118, bold=True)
    draw.text((47, 30), top_left_txt, font=font_big_title, fill=(20, 83, 45))
    draw.text((740, 40), top_right_txt, font=font_right_title, fill=(20, 83, 45))
    _draw_outlined_text(draw, (42, 24), top_left_txt, font_big_title, (22, 163, 74), (255, 255, 255), width=6)
    _draw_outlined_text(draw, (735, 34), top_right_txt, font_right_title, (22, 163, 74), (255, 255, 255), width=6)

    _draw_starburst_polygon(draw, cx=1050, cy=215, outer_r=118, inner_r=86, points=14, fill=(138, 226, 232), outline=(45, 130, 148), width=4)
    badge_txt = (getattr(cover_plan, "badge_text", "") or "NO PREP").strip()
    b_words = badge_txt.split()
    f_badge_1 = _fit_font_to_width(b_words[0] if b_words else "NO", max_width=135, start_size=40, bold=True)
    f_badge_2 = _fit_font_to_width(" ".join(b_words[1:]) if len(b_words) > 1 else "PREP", max_width=135, start_size=40, bold=True)
    w1 = f_badge_1.getbbox(b_words[0] if b_words else "NO")[2]
    w2 = f_badge_2.getbbox(" ".join(b_words[1:]) if len(b_words) > 1 else "PREP")[2]
    draw.text((1050 - w1 // 2, 174), b_words[0] if b_words else "NO", fill=(22, 78, 99), font=f_badge_1)
    draw.text((1050 - w2 // 2, 214), " ".join(b_words[1:]) if len(b_words) > 1 else "PREP", fill=(22, 78, 99), font=f_badge_2)

    ws_only_count = len(pages)
    avail_ws_pngs = worksheet_png_pages[:ws_only_count] if ws_only_count > 0 else worksheet_png_pages
    card_specs = [
        (0, -10.0, 225, 430, (370, 470)),
        (1, 8.0, 565, 420, (370, 470)),
        (2 if len(avail_ws_pngs) > 2 else 0, -6.0, 210, 815, (350, 445)),
        (3 if len(avail_ws_pngs) > 3 else 1, 5.0, 560, 775, (370, 470)),
    ]
    for p_idx, angle_deg, px_c, py_c, (max_w, max_h) in card_specs:
        if p_idx < len(avail_ws_pngs):
            try:
                pg_img = Image.open(io.BytesIO(avail_ws_pngs[p_idx])).convert("RGBA")
                pg_img.thumbnail((max_w, max_h), Image.Resampling.BILINEAR)
                framed = Image.new("RGBA", (pg_img.width + 14, pg_img.height + 14), (255, 255, 255, 255))
                f_draw = ImageDraw.Draw(framed)
                f_draw.rectangle([0, 0, framed.width - 1, framed.height - 1], outline=(55, 65, 81), width=3)
                framed.paste(pg_img, (7, 7), pg_img)
                rot = framed.rotate(angle_deg, expand=True, resample=Image.Resampling.BILINEAR)
                cover.paste(rot, (int(px_c - rot.width // 2), int(py_c - rot.height // 2)), rot)
            except Exception:
                pass

    _draw_starburst_polygon(draw, cx=845, cy=935, outer_r=112, inner_r=82, points=14, fill=(134, 239, 172), outline=(22, 163, 74), width=4)
    pg_num_str = str(len(pages))
    f_pg_big = _fit_font_to_width(pg_num_str, max_width=130, start_size=52, bold=True)
    f_pg_sub = _load_pil_font(20, bold=True)
    wn = f_pg_big.getbbox(pg_num_str)[2]
    draw.text((845 - wn // 2, 886), pg_num_str, fill=(21, 128, 61), font=f_pg_big)
    draw.text((845 - 50, 938), "PRINTABLE", fill=(21, 128, 61), font=f_pg_sub)
    draw.text((845 - 28, 958), "PAGES", fill=(21, 128, 61), font=f_pg_sub)

    _draw_detective_mascot(draw, cx=1055, cy=945, scale_px=235)

    brand_box = [42, 1085, 825, 1168]
    draw.rounded_rectangle(brand_box, radius=24, fill=(254, 249, 195), outline=(202, 138, 4), width=5)
    f_brand = _fit_font_to_width("Happy paws learning", max_width=730, start_size=70, bold=True)
    draw.text((72, 1098), "Happy paws learning", font=f_brand, fill=(20, 83, 45))
    _draw_outlined_text(draw, (68, 1094), "Happy paws learning", f_brand, (22, 163, 74), (255, 255, 255), width=4)

    mini_tag = [845, 1106, 1162, 1158]
    draw.rounded_rectangle(mini_tag, radius=14, fill=(254, 240, 138), outline=(180, 83, 9), width=3)
    f_mini = _load_pil_font(18, bold=True)
    draw.text((860, 1121), "HAPPY PAWS LEARNING", fill=(120, 53, 15), font=f_mini)

    _ = _collect_real_worksheet_images(pages, categories_map, cfg)
    out_buf = io.BytesIO()
    cover.save(out_buf, format="PNG", compress_level=3)
    return out_buf.getvalue()


def select_4_preview_pages(pages: list[PageData]) -> list[int]:
    if len(pages) <= 4:
        return [p.page_num for p in pages]
    picked: list[int] = []
    seen_topics: set[str] = set()
    for p in pages:
        if p.topic not in seen_topics:
            seen_topics.add(p.topic)
            picked.append(p.page_num)
        if len(picked) == 4:
            break
    if len(picked) < 4:
        step = max(1, len(pages) // 4)
        for num in range(1, len(pages) + 1, step):
            if num not in picked:
                picked.append(num)
            if len(picked) == 4:
                break
    return sorted(picked[:4])


def build_tpt_listing_kit(cfg: WorksheetConfig, pages: list[PageData]) -> dict[str, str]:
    grade_tag = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])["grade_tag"]
    topic_names = []
    for p in pages:
        clean_t = p.title.split(" — ")[0].split(" (Page")[0].split(" • ")[0]
        if clean_t not in topic_names:
            topic_names.append(clean_t)
    topics_bullet = "\n".join(f"• {t}" for t in topic_names[:15])
    if len(topic_names) > 15:
        topics_bullet += f"\n• ...and {len(topic_names) - 15} more US math skills"

    title = (
        f"{grade_tag} Math No Prep Printable Worksheets | {len(pages)} Pages {cfg.difficulty} "
        f"(US Standards + Answer Key)"
    )[:100]

    tags = ", ".join([
        "no prep printable",
        f"{grade_tag.lower()} math",
        f"{grade_tag.lower()} worksheets",
        "common core math",
        "printable worksheets",
        "morning work",
        "math centers",
        "homeschool math",
        "answer key included",
        cfg.difficulty.lower(),
    ])

    description = f"""Save time with these No Prep Printable {grade_tag} US Math Worksheets ({len(pages)} worksheet pages, {cfg.difficulty} level) plus a full Answer Key overlaid directly on matching worksheet pages, formatted on standard 8.5" x 11" pages!

WHAT IS INCLUDED ({len(pages)} WORKSHEET PAGES + ANSWER KEY):
{topics_bullet}
• Matching Answer Key pages showing answers right on the worksheet layout

KEY FEATURES:
• No prep printable — just print and go on 8.5" x 11" US Letter paper
• Aligned with US elementary math topics and varied layouts
• Selectable frames and fonts with instant 1-page preview
• Ideal for morning work, math centers, small groups, homework, and sub plans"""

    return {"title": title, "tags": tags, "description": description}


def build_zip_bundle(
    full_pdf: bytes,
    preview_pdf: bytes,
    cover_png: bytes,
    preview_pngs: list[tuple[int, bytes]],
    listing_kit: dict[str, str],
    seed: int,
) -> bytes:
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as zf:
        zf.writestr(f"no_prep_printable_math_worksheet_8.5x11_seed_{seed}.pdf", full_pdf)
        zf.writestr(f"tpt_4_page_preview_seed_{seed}.pdf", preview_pdf)
        zf.writestr("cover_1x1_square_no_prep_printable.png", cover_png)
        for p_num, png_b in preview_pngs:
            zf.writestr(f"tpt_preview_page_{p_num}.png", png_b)
        zf.writestr(
            "tpt_listing_details.txt",
            f"TITLE:\n{listing_kit['title']}\n\nTAGS:\n{listing_kit['tags']}\n\nDESCRIPTION:\n{listing_kit['description']}\n",
        )
    return zbuf.getvalue()
