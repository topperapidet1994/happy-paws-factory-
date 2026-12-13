import copy
import io
import math
import random
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


APP_DIR = Path(__file__).resolve().parent
SDCARD_DIR = Path("/sdcard/worksheet_factory")
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}

GRADE_LEVELS = {
    "Pre-K (Ages 3-4)": {"min_n": 1, "max_n": 5, "max_add": 5, "grade_tag": "Pre-K"},
    "Kindergarten (Ages 5-6)": {"min_n": 1, "max_n": 10, "max_add": 10, "grade_tag": "Kindergarten"},
    "Grade 1 (Ages 6-7)": {"min_n": 1, "max_n": 15, "max_add": 15, "grade_tag": "Grade 1"},
    "Grade 2 (Ages 7-8)": {"min_n": 2, "max_n": 20, "max_add": 20, "grade_tag": "Grade 2"},
    "Grade 3 (Ages 8-9)": {"min_n": 3, "max_n": 25, "max_add": 25, "grade_tag": "Grade 3"},
}


def _build_30_topics_for_grade(grade_tag: str) -> dict[str, tuple[str, str, str]]:
    if grade_tag == "Pre-K":
        specs = [
            ("Count Objects 1–5", "Count the pictures in each box and write the number.", "count_box"),
            ("Match Pictures to Numbers", "Count the pictures on the left and draw a line to the matching number.", "match_num"),
            ("Compare Group Sizes", "Compare Left and Right picture groups and write > or <.", "compare_sym"),
            ("Find the Bigger Group", "Count both groups and write the larger number.", "pick_max"),
            ("Find the Smaller Group", "Count both groups and write the smaller number.", "pick_min"),
            ("AB Picture Patterns", "Look at the AB pattern and circle A, B, or C for what comes next.", "pattern_abc"),
            ("ABB Picture Patterns", "Look at the ABB pattern and circle A, B, or C for what comes next.", "pattern_abc"),
            ("AAB Picture Patterns", "Look at the AAB pattern and circle A, B, or C for what comes next.", "pattern_abc"),
            ("Add Within 5", "Solve each addition problem and write the sum in the box.", "add_row"),
            ("Take Away Within 5", "Solve each subtraction problem and write the answer in the box.", "sub_row"),
            ("One More Object", "Add 1 to the starting number and write the answer in the box.", "step_one_more"),
            ("One Less Object", "Subtract 1 from the starting number and write the answer in the box.", "step_one_less"),
            ("Same Number Pairs", "Compare both sides and write = when equal or > / <.", "compare_sym"),
            ("Count & Add 1 More", "Add 1 to the number and write the answer in the box.", "step_one_more"),
            ("Count & Take 1 Away", "Subtract 1 from the number and write the answer in the box.", "step_one_less"),
            ("Picture Value Key (1–3)", "Use the picture values at the top to solve each box.", "value_grid"),
            ("Missing Number Before", "Write the number that comes right before in the box.", "missing_before"),
            ("Missing Number After", "Write the number that comes right after in the box.", "missing_after"),
            ("Shape & Picture Pairs", "Match each picture group on the left to its matching set on the right.", "match_pair"),
            ("Sort More vs. Less", "Compare Left and Right sets and write > or <.", "compare_sym"),
            ("Count & Circle Next", "Follow the repeating picture order and circle A, B, or C.", "pattern_abc"),
            ("Put Together Sets", "Add the numbers and write the total in the box.", "add_row"),
            ("Left Over Objects", "Subtract the second number from the first and write what remains.", "sub_row"),
            ("Double the Small Group", "Add the number to itself and write the total.", "double_add"),
            ("Compare Small Groups", "Compare Left and Right groups and write >, <, or =.", "compare_sym"),
            ("Complete the Sequence", "Look at the pattern and circle the picture choice (A, B, or C).", "pattern_abc"),
            ("Count by 1s Grid", "Count the pictures in each grid box and write the count.", "count_box"),
            ("Match Quantities", "Draw a line from each left picture set to its matching number.", "match_num"),
            ("Easy Sum Boxes", "Add the numbers and write the sum in the box.", "add_row"),
            ("Mixed Pre-K Number Check", "Count the pictures in each box and write the number.", "count_box"),
        ]
    elif grade_tag == "Kindergarten":
        specs = [
            ("Counting & Cardinality (1–10)", "Count the pictures in each box and write the number.", "count_box"),
            ("Comparing Groups (>, <, =)", "Count both sides and write >, <, or = in the middle box.", "compare_sym"),
            ("Match Pictures to Numbers", "Count the pictures on the left and draw a line to the matching number.", "match_num"),
            ("Greater Number Box", "Count both groups and write the greater number.", "pick_max"),
            ("Less Number Box", "Count both groups and write the smaller number.", "pick_min"),
            ("Addition to 10", "Solve each addition problem and write the sum in the box.", "add_row"),
            ("Subtraction from 10", "Solve each subtraction problem and write the answer in the box.", "sub_row"),
            ("Picture Patterns (A, B, C)", "Look at the pattern and circle the picture choice (A, B, or C) that comes next.", "pattern_abc"),
            ("Picture Value Grid", "Use the picture values at the top to solve each box.", "value_grid"),
            ("Make 5 / Make 10 Sums", "Add the numbers and write the sum in the box.", "add_row"),
            ("Take Apart Within 10", "Subtract the second number from the first and write what is left.", "sub_row"),
            ("Number After Check", "Write the number that comes right after in the box.", "missing_after"),
            ("Number Before Check", "Write the number that comes right before in the box.", "missing_before"),
            ("Count & Compare Sets", "Compare Left and Right groups and write >, <, or =.", "compare_sym"),
            ("Simple Addition Within 10", "Add the two numbers and write the sum in the box.", "num_step_add"),
            ("Simple Subtraction Within 10", "Subtract the second number from the first and write the answer in the box.", "num_step_sub"),
            ("Doubles Within 10", "Add the number to itself and write the sum in the box.", "double_add"),
            ("1 More Than Number", "Add 1 to the number and write the answer in the box.", "step_one_more"),
            ("1 Less Than Number", "Subtract 1 from the number and write the answer in the box.", "step_one_less"),
            ("Matching Sets to Digits", "Draw a line from each group on the left to its matching number.", "match_num"),
            ("Which Group Has More?", "Count both groups and write the greater number.", "pick_max"),
            ("Which Group Has Fewer?", "Count both groups and write the smaller number.", "pick_min"),
            ("Repeating Visual Patterns", "Follow the pattern and circle A, B, or C for the next picture.", "pattern_abc"),
            ("Picture Value Sums & Diffs", "Use the picture values at the top to solve each box.", "value_grid"),
            ("Plus 1 / Plus 2 Facts", "Add the numbers and write the sum in the box.", "add_row"),
            ("Minus 1 / Minus 2 Facts", "Subtract the second number from the first and write what is left.", "sub_row"),
            ("Equal or Not Equal", "Compare both sides and write >, <, or =.", "compare_sym"),
            ("Find Missing Number (+)", "Write the missing number in the box to complete the addition.", "missing_add_part"),
            ("Find Missing Number (-)", "Write the missing number in the box to complete the subtraction.", "missing_sub_part"),
            ("Kindergarten Math Review", "Count the pictures in each box and write the number.", "count_box"),
        ]
    elif grade_tag == "Grade 1":
        specs = [
            ("Counting to 15 & Beyond", "Count the pictures in each box and write the number.", "count_box"),
            ("Compare Numbers (>, <, =)", "Count both sides and write >, <, or = in the middle box.", "compare_sym"),
            ("Match Sets to Numbers", "Count the pictures on the left and draw a line to the matching number.", "match_num"),
            ("Greater Value Selection", "Count both sides and write the greater number.", "pick_max"),
            ("Less Value Selection", "Count both sides and write the smaller number.", "pick_min"),
            ("Addition Within 15", "Solve each addition problem and write the sum in the box.", "add_row"),
            ("Subtraction Within 15", "Solve each subtraction problem and write the answer in the box.", "sub_row"),
            ("Picture Pattern Choices", "Look at the pattern and circle the picture choice (A, B, or C) that comes next.", "pattern_abc"),
            ("Picture Value Grid", "Use the picture values at the top to solve each box.", "value_grid"),
            ("Missing Addend", "Write the missing number in the box needed to complete the sum.", "missing_add_part"),
            ("Missing Subtrahend", "Write the missing number in the box subtracted to get the result.", "missing_sub_part"),
            ("Doubles & Near Doubles", "Add the number to itself and write the sum.", "double_add"),
            ("Add 3 Numbers", "Add the three numbers together and write the total in the box.", "triple_add"),
            ("Number Before", "Write the number that comes right before in the box.", "missing_before"),
            ("Number After", "Write the number that comes right after in the box.", "missing_after"),
            ("Compare Sums vs. Counts", "Compare both sides and write >, <, or =.", "compare_sym"),
            ("Take Away & Compare", "Subtract the second number from the first and write what is left.", "sub_row"),
            ("Skip Count by 2s", "Count by 2s and write the missing number in the box.", "skip_count_2"),
            ("Even or Odd Check", "Write EVEN or ODD in the box for each number.", "even_odd"),
            ("Fact Family Addition", "Add the numbers and write the sum in the box.", "add_row"),
            ("Fact Family Subtraction", "Subtract the second number from the first and write what is left.", "sub_row"),
            ("Greater Number Challenge", "Count both groups and write the greater number.", "pick_max"),
            ("Smaller Number Challenge", "Count both groups and write the smaller number.", "pick_min"),
            ("Pattern Completion (A/B/C)", "Follow the visual pattern and circle A, B, or C.", "pattern_abc"),
            ("Picture Value Equations", "Use the picture values at the top to solve each box.", "value_grid"),
            ("Add Within 15 Grid", "Add the numbers and write the sum in the box.", "add_row"),
            ("Subtract Within 15 Grid", "Subtract the second number from the first and write what is left.", "sub_row"),
            ("Match Quantities to Values", "Draw a line from each group on the left to its matching number.", "match_num"),
            ("Addition Facts Within 15", "Add the two numbers and write the sum in the box.", "num_step_add"),
            ("Grade 1 Math Mixed Practice", "Count the pictures in each box and write the number.", "count_box"),
        ]
    elif grade_tag == "Grade 2":
        specs = [
            ("Counting & Grouping (Up to 20)", "Count the pictures in each box and write the number.", "count_box"),
            ("Comparing Values (>, <, =)", "Compare both sides and write >, <, or = in the middle box.", "compare_sym"),
            ("Match Groups to Numbers", "Count the pictures on the left and draw a line to the matching number.", "match_num"),
            ("Identify Greater Number", "Count both sides and write the greater number.", "pick_max"),
            ("Identify Lesser Number", "Count both sides and write the smaller number.", "pick_min"),
            ("Addition Within 20", "Solve each addition problem and write the sum in the box.", "add_row"),
            ("Subtraction Within 20", "Solve each subtraction problem and write the answer in the box.", "sub_row"),
            ("Complex Picture Patterns", "Look at the pattern and circle the picture choice (A, B, or C) that comes next.", "pattern_abc"),
            ("Picture Value Grid", "Use the picture values at the top to solve each box.", "value_grid"),
            ("Missing Addend to 20", "Write the missing addend in the box that completes the addition.", "missing_add_part"),
            ("Missing Number in Subtraction", "Write the missing number in the box for the subtraction sentence.", "missing_sub_part"),
            ("Repeated Addition (Groups)", "Add the numbers and write the sum in the box.", "add_row"),
            ("Skip Counting by 2s", "Complete the skip-counting by 2s in the box.", "skip_count_2"),
            ("Skip Counting by 5s", "Complete the skip-counting by 5s in the box.", "skip_count_5"),
            ("Even & Odd Numbers", "Write EVEN or ODD in the box for each number.", "even_odd"),
            ("Two-Step Add & Subtract", "Add the first two numbers, subtract the third, and write the answer.", "add_sub_mix"),
            ("Number Before", "Write the number that comes right before in the box.", "missing_before"),
            ("Number After", "Write the number that comes right after in the box.", "missing_after"),
            ("Doubles Facts Within 20", "Add the number to itself and write the sum.", "double_add"),
            ("Greater of Two Sets", "Count both groups and write the greater number.", "pick_max"),
            ("Smaller of Two Sets", "Count both groups and write the smaller number.", "pick_min"),
            ("Compare Expressions (>, <, =)", "Compare both sides and write >, <, or =.", "compare_sym"),
            ("Subtract & Check Remainder", "Subtract the second number from the first and write what is left.", "sub_row"),
            ("Pattern Recognition (A/B/C)", "Follow the visual sequence and circle A, B, or C.", "pattern_abc"),
            ("Picture Value Algebra", "Use the picture values at the top to solve each box.", "value_grid"),
            ("Three-Number Addition", "Add the three numbers together and write the sum in the box.", "triple_add"),
            ("Match Sets to Totals", "Draw a line from each left group to its matching number.", "match_num"),
            ("Addition & Subtraction Within 20", "Solve the problem and write the answer in the box.", "num_step_add"),
            ("Subtraction Practice to 20", "Subtract the second number from the first and write what is left.", "sub_row"),
            ("Grade 2 Math Mixed Review", "Count the pictures in each box and write the number.", "count_box"),
        ]
    else:
        specs = [
            ("Counting & Arrays (Up to 25)", "Count the pictures in each box and write the number.", "count_box"),
            ("Compare Quantities (>, <, =)", "Compare both sides and write >, <, or = in the middle box.", "compare_sym"),
            ("Match Arrays to Numbers", "Count the pictures on the left and draw a line to the matching number.", "match_num"),
            ("Greater Value Comparison", "Count both sides and write the greater number.", "pick_max"),
            ("Lesser Value Comparison", "Count both sides and write the smaller number.", "pick_min"),
            ("Addition Within 25", "Solve each addition problem and write the sum in the box.", "add_row"),
            ("Subtraction Within 25", "Solve each subtraction problem and write the answer in the box.", "sub_row"),
            ("Pattern Rules (A, B, C)", "Look at the pattern and circle the picture choice (A, B, or C) that comes next.", "pattern_abc"),
            ("Picture Value Grid", "Use the picture values at the top to solve each box.", "value_grid"),
            ("Equal Groups Multiplication", "Multiply the equal groups and write the total in the box.", "mul_groups"),
            ("Missing Addend", "Write the missing number in the box to complete the addition.", "missing_add_part"),
            ("Missing Number Subtraction", "Write the missing number in the box for the subtraction problem.", "missing_sub_part"),
            ("Skip Count by 2s", "Write the next number in the skip-by-2s sequence in the box.", "skip_count_2"),
            ("Skip Count by 5s", "Write the next number in the skip-by-5s sequence in the box.", "skip_count_5"),
            ("Skip Count by 10s", "Write the next number in the skip-by-10s sequence in the box.", "skip_count_10"),
            ("Even or Odd Numbers", "Write EVEN or ODD in the box for each number.", "even_odd"),
            ("Two-Step Operations (+ / -)", "Add the first two numbers, subtract the third, and write the answer.", "add_sub_mix"),
            ("Three-Term Addition", "Add all three numbers and write the total sum in the box.", "triple_add"),
            ("Doubles Check", "Add the number to itself and write the total.", "double_add"),
            ("Greater Number Challenge", "Count both groups and write the greater number.", "pick_max"),
            ("Smaller Number Challenge", "Count both groups and write the smaller number.", "pick_min"),
            ("Compare Values (>, <, =)", "Compare both sides and write >, <, or =.", "compare_sym"),
            ("Array Multiplication", "Multiply the equal groups and write the total in the box.", "mul_groups"),
            ("Number Before", "Write the number that comes right before in the box.", "missing_before"),
            ("Number After", "Write the number that comes right after in the box.", "missing_after"),
            ("Picture Value Challenge", "Use the picture values at the top to solve each box.", "value_grid"),
            ("Pattern Choices (A, B, C)", "Follow the visual sequence and circle A, B, or C.", "pattern_abc"),
            ("Match Quantities to Counts", "Draw a line from each left group to its matching number.", "match_num"),
            ("Subtraction Within 25", "Subtract the second number from the first and write what is left.", "sub_row"),
            ("Grade 3 Math Mixed Mastery", "Count the pictures in each box and write the number.", "count_box"),
        ]

    prefix = grade_tag.lower().replace(" ", "_").replace("-", "_")
    out: dict[str, tuple[str, str, str]] = {}
    for idx, (title, inst, kind) in enumerate(specs, start=1):
        key = f"{prefix}_t{idx:02d}"
        out[key] = (f"{idx}. {title}", inst, kind)
    return out


GRADE_TOPICS: dict[str, dict[str, tuple[str, str, str]]] = {
    grade_name: _build_30_topics_for_grade(meta["grade_tag"])
    for grade_name, meta in GRADE_LEVELS.items()
}

TOPICS: dict[str, tuple[str, str, str]] = {}
for _g_topics in GRADE_TOPICS.values():
    TOPICS.update(_g_topics)

DIFFICULTY_PROFILES = {
    "Easy": {"label": "Easy", "scale": 0.7},
    "Medium": {"label": "Medium", "scale": 1.0},
    "Challenge": {"label": "Challenge", "scale": 1.25},
}

FRAME_OPTIONS = {
    "Auto (Varied)": -1,
    "Rounded Frame": 0,
    "Double Dashed Frame": 1,
    "Pill Frame": 2,
    "Top-Bottom Bar Frame": 3,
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

CUTE_FONT_KEYWORDS = (
    "kgprimarypenmanship",
    "fredoka",
    "baloo",
    "comfortaa",
    "quicksand",
    "nunito",
    "patrickhand",
    "pacifico",
    "lobster",
    "chewy",
    "bubblegum",
    "indieflower",
    "shadowsintolight",
    "amatic",
    "caveat",
    "dancingscript",
    "sacramento",
    "comic",
    "chalk",
    "cute",
    "kids",
    "playful",
    "hand",
)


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
    use_reference_layout: bool = False
    follow_reference_palette: bool = False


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


def _ref_palette_fallback(ref_spec: Any) -> tuple[str, str]:
    accent = getattr(ref_spec, "suggested_accent_hex", None)
    tint = getattr(ref_spec, "suggested_tint_hex", None)
    if accent and tint:
        return str(accent), str(tint)

    rgb = getattr(ref_spec, "dominant_rgb", None)
    if isinstance(rgb, (tuple, list)) and len(rgb) >= 3:
        r = max(0, min(255, int(rgb[0] * 0.72)))
        g = max(0, min(255, int(rgb[1] * 0.72)))
        b = max(0, min(255, int(rgb[2] * 0.72)))
        acc_hex = f"#{r:02X}{g:02X}{b:02X}"
        tr = max(0, min(255, int(r + (255 - r) * 0.86)))
        tg = max(0, min(255, int(g + (255 - g) * 0.86)))
        tb = max(0, min(255, int(b + (255 - b) * 0.86)))
        return acc_hex, f"#{tr:02X}{tg:02X}{tb:02X}"

    return "#1E3A8A", "#EFF6FF"


def get_topics_for_grade(grade_level: str) -> dict[str, tuple[str, str, str]]:
    if grade_level in GRADE_TOPICS:
        return dict(GRADE_TOPICS[grade_level])
    return dict(GRADE_TOPICS["Kindergarten (Ages 5-6)"])


def _is_cute_font_path(p: Path) -> bool:
    s = f"{p.parent.name}/{p.stem}".lower().replace("-", "").replace("_", "").replace(" ", "")
    return any(kw in s for kw in CUTE_FONT_KEYWORDS)


def discover_available_fonts(extra_font_path: Path | str | None = None) -> dict[str, str]:
    fonts: dict[str, str] = {}
    search_files: list[Path] = []

    if extra_font_path:
        ep = Path(extra_font_path)
        if ep.exists() and ep.is_file() and ep.suffix.lower() == ".ttf":
            search_files.append(ep)

    for base in [APP_DIR, SDCARD_DIR]:
        for sub in [base, base / "fonts"]:
            if sub.exists() and sub.is_dir():
                for p in sorted(sub.rglob("*.ttf"), key=lambda x: x.name.lower()):
                    if p not in search_files:
                        search_files.append(p)

    sys_font_dir = Path("/usr/share/fonts/truetype")
    if sys_font_dir.exists() and sys_font_dir.is_dir():
        cute_sys: list[Path] = []
        other_sys: list[Path] = []
        for p in sorted(sys_font_dir.rglob("*.ttf"), key=lambda x: x.name.lower()):
            if "italic" in p.stem.lower() or "oblique" in p.stem.lower():
                continue
            if _is_cute_font_path(p):
                cute_sys.append(p)
            else:
                other_sys.append(p)
        for p in (cute_sys + other_sys)[:28]:
            if p not in search_files:
                search_files.append(p)

    for p in search_files:
        prefix_cute = "✨ " if _is_cute_font_path(p) else ""
        label = f"{prefix_cute}{p.stem}"
        if label in fonts and str(fonts[label]) != str(p):
            label = f"{prefix_cute}{p.stem} ({p.parent.name})"
        fonts[label] = str(p)

    return fonts


def register_display_font(
    font_choice: str = "Auto (Default)",
    custom_font_path: Path | str | None = None,
) -> str:
    font_name = "WorksheetDisplayFont"
    available = discover_available_fonts(extra_font_path=custom_font_path)

    chosen_path: str | None = None
    if font_choice and font_choice != "Auto (Default)" and font_choice in available:
        chosen_path = available[font_choice]
    elif available:
        chosen_path = next(iter(available.values()))

    if chosen_path:
        try:
            pdfmetrics.registerFont(TTFont(font_name, chosen_path))
            return font_name
        except Exception:
            pass
    return "Helvetica-Bold"


def _load_pil_font(size: int, bold: bool = False):
    candidates = [
        APP_DIR / "fonts" / "KGPrimaryPenmanship.ttf",
        SDCARD_DIR / "fonts" / "KGPrimaryPenmanship.ttf",
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf") if bold else Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ]
    for fp in candidates:
        if fp.exists():
            try:
                return ImageFont.truetype(str(fp), size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def scan_categorized_images(
    extra_category_dirs: dict[str, Path] | None = None,
) -> dict[str, list[Path]]:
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
                    has_subdirs = any(sub.is_dir() for sub in item.iterdir())
                    if has_subdirs:
                        for sub in sorted(item.iterdir(), key=lambda x: x.name.lower()):
                            if sub.is_dir():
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
    return categories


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
    shuffled = list(image_pool)
    rng.shuffle(shuffled)

    for img_path in shuffled:
        if len(selected) >= num_items:
            break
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
    if grade_tag == "Pre-K":
        return (1, 5)
    if grade_tag == "Kindergarten":
        return (1, 10)
    g = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Grade 1 (Ages 6-7)"])
    d = DIFFICULTY_PROFILES.get(cfg.difficulty, DIFFICULTY_PROFILES["Medium"])
    low = g["min_n"]
    high = max(low + 4, int(round(g["max_n"] * d["scale"])))
    return low, min(25, high)


def _row_count_for_grade_and_diff(
    cfg: WorksheetConfig,
    grade_tag: str,
    default_even: int = 4,
    default_odd: int = 5,
    variant_index: int = 0,
    rng: random.Random | None = None,
) -> int:
    jitter = rng.choice([-1, 0, 1]) if rng is not None else 0
    if grade_tag == "Pre-K" or cfg.difficulty == "Easy":
        base = 3 if (variant_index % 2 == 0) else 4
        return max(3, min(4, base + jitter))
    if grade_tag == "Kindergarten":
        base = 4 if (variant_index % 2 == 0) else 5
        return max(4, min(5, base + jitter))
    if cfg.difficulty == "Challenge" or grade_tag in ("Grade 2", "Grade 3"):
        base = 5 if (variant_index % 2 == 0) else 6
        return max(4, min(6, base + jitter))
    base = default_even if (variant_index % 2 == 0) else default_odd
    return max(3, min(6, base + jitter))


def _clean_label(raw: str) -> str:
    return raw.replace("_", " ").replace("-", " ").strip().title() or "Item"


def _build_expr_item(
    kind: str,
    idx: int,
    src: tuple[str, str | None],
    low: int,
    high: int,
    grade_tag: str,
    rng: random.Random,
) -> dict:
    cap_hi = min(10, high) if grade_tag in ("Pre-K", "Kindergarten") else high
    n1 = rng.randint(low, max(low + 2, cap_hi))
    n2 = rng.randint(1, max(2, min(5, cap_hi // 2)))
    n3 = rng.randint(1, 3)

    if kind == "step_one_more":
        base_v = max(1, min(cap_hi - 1, n1))
        tokens = [("txt", f"{base_v} + 1 ="), ("box", "ans")]
        ans = str(base_v + 1)
    elif kind == "step_one_less":
        base_v = max(2, min(cap_hi, n1))
        tokens = [("txt", f"{base_v} - 1 ="), ("box", "ans")]
        ans = str(base_v - 1)
    elif kind == "missing_before":
        target_n = max(2, min(cap_hi, n1))
        tokens = [("box", "blank"), ("txt", f", {target_n}")]
        ans = str(target_n - 1)
    elif kind == "missing_after":
        start_n = max(1, min(cap_hi - 1, n1))
        tokens = [("txt", f"{start_n},"), ("box", "blank")]
        ans = str(start_n + 1)
    elif kind == "num_step_add":
        if grade_tag in ("Pre-K", "Kindergarten"):
            a_v = rng.randint(1, 5)
            b_v = rng.randint(1, 5)
        else:
            a_v, b_v = n1, n2
        tokens = [("txt", f"{a_v} + {b_v} ="), ("box", "ans")]
        ans = str(a_v + b_v)
    elif kind == "num_step_sub":
        if grade_tag in ("Pre-K", "Kindergarten"):
            hi_v = rng.randint(3, 10)
            sub_v = rng.randint(1, hi_v - 1)
        else:
            hi_v = max(n1, n2 + 1)
            sub_v = n2
        tokens = [("txt", f"{hi_v} - {sub_v} ="), ("box", "ans")]
        ans = str(hi_v - sub_v)
    elif kind == "missing_add_part":
        if grade_tag in ("Pre-K", "Kindergarten"):
            part_a = rng.randint(1, 7)
            part_b = rng.randint(1, 10 - part_a)
        else:
            part_a, part_b = n1, n2
        total_v = part_a + part_b
        tokens = [("txt", f"{part_a} +"), ("box", "blank"), ("txt", f"= {total_v}")]
        ans = str(part_b)
    elif kind == "missing_sub_part":
        if grade_tag in ("Pre-K", "Kindergarten"):
            hi_v = rng.randint(3, 10)
            sub_v = rng.randint(1, hi_v - 1)
        else:
            hi_v = max(n1 + n2, n2 + 2)
            sub_v = n2
        rem_v = hi_v - sub_v
        tokens = [("txt", f"{hi_v} -"), ("box", "blank"), ("txt", f"= {rem_v}")]
        ans = str(sub_v)
    elif kind == "triple_add":
        tokens = [("txt", f"{n1} + {n2} + {n3} ="), ("box", "ans")]
        ans = str(n1 + n2 + n3)
    elif kind == "skip_count_2":
        s0 = rng.randint(1, 10) * 2
        tokens = [("txt", f"{s0}, {s0 + 2},"), ("box", "blank")]
        ans = str(s0 + 4)
    elif kind == "skip_count_5":
        s0 = rng.randint(1, 6) * 5
        tokens = [("txt", f"{s0}, {s0 + 5},"), ("box", "blank")]
        ans = str(s0 + 10)
    elif kind == "skip_count_10":
        s0 = rng.randint(1, 4) * 10
        tokens = [("txt", f"{s0}, {s0 + 10},"), ("box", "blank")]
        ans = str(s0 + 20)
    elif kind == "even_odd":
        val_eo = rng.randint(low, max(low + 5, high + 3))
        tokens = [("txt", f"{val_eo} ->"), ("box", "ans")]
        ans = "EVEN" if val_eo % 2 == 0 else "ODD"
    elif kind == "add_sub_mix":
        hi_mix = n1 + n2
        sub_part = rng.randint(1, max(1, hi_mix - 1))
        tokens = [("txt", f"{n1} + {n2} - {sub_part} ="), ("box", "ans")]
        ans = str(hi_mix - sub_part)
    else:
        g_cnt = rng.randint(2, 5)
        per_g = rng.randint(1, max(2, min(6, high // 2)))
        tokens = [("txt", f"{g_cnt} x {per_g} ="), ("box", "ans")]
        ans = str(g_cnt * per_g)

    return {
        "idx": idx,
        "kind": kind,
        "src": src,
        "tokens": tokens,
        "answer": ans,
    }


def _item_signature_in_page(page: PageData, item: dict) -> str | None:
    if "left_n" in item and "right_n" in item:
        op_s = str(item.get("op_sym", item.get("kind", "cmp")))
        return f"{op_s}:{int(item['left_n'])}:{int(item['right_n'])}"
    if "tokens" in item and isinstance(item["tokens"], list):
        tok_txt = " ".join(str(v) for _, v in item["tokens"] if str(v).strip())
        return f"tok:{tok_txt}" if tok_txt else None
    return None


def _rebuild_single_item_non_duplicate(
    page: PageData,
    item_idx_0: int,
    cfg: WorksheetConfig,
    pool: list[Path],
    rng: random.Random,
    forbidden_sigs: set[str],
) -> dict:
    grade_tag = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])["grade_tag"]
    low, high = _number_range(cfg, grade_tag)
    max_sum = 5 if grade_tag == "Pre-K" else (10 if grade_tag == "Kindergarten" else min(25, GRADE_LEVELS[cfg.grade_level]["max_add"]))
    kind = page.format_kind
    item_num = item_idx_0 + 1
    src = pick_unique_sources(1, rng, pool)[0]

    cand: dict = {
        "idx": item_num,
        "kind": kind,
        "src": src,
        "tokens": [("txt", "1 + 1 ="), ("box", "ans")],
        "answer": "2",
    }

    for _ in range(50):
        if kind in ("add_row", "sub_row", "double_add"):
            if kind == "sub_row":
                total = rng.randint(3, max_sum)
                take = rng.randint(1, max(1, total - 1))
                cand = {"idx": item_num, "src": src, "op_sym": "-", "left_n": total, "right_n": take, "answer": str(total - take)}
            elif kind == "double_add":
                a = rng.randint(1, max(2, max_sum // 2))
                cand = {"idx": item_num, "src": src, "op_sym": "+", "left_n": a, "right_n": a, "answer": str(a * 2)}
            else:
                a = rng.randint(1, max(1, max_sum - 1))
                b = rng.randint(1, max(1, max_sum - a))
                cand = {"idx": item_num, "src": src, "op_sym": "+", "left_n": a, "right_n": b, "answer": str(a + b)}
        elif kind == "compare_sym":
            ln, rn = rng.randint(low, high), rng.randint(low, high)
            sym = "=" if (rng.random() < 0.25 and ln == rn) else (">" if ln > rn else ("<" if ln < rn else "="))
            cand = {"idx": item_num, "left_src": src, "right_src": src, "left_n": ln, "right_n": rn, "answer": sym}
        elif kind in ("pick_max", "pick_min"):
            a, b = rng.sample(range(low, max(high, low + 4) + 1), 2)
            ans = max(a, b) if kind == "pick_max" else min(a, b)
            cand = {"idx": item_num, "ask_max": kind == "pick_max", "left_src": src, "right_src": src, "left_n": a, "right_n": b, "answer": str(ans)}
        else:
            cand = _build_expr_item(kind, item_num, src, low, high, grade_tag, rng)

        sig = _item_signature_in_page(page, cand)
        if sig is None or sig not in forbidden_sigs:
            return cand

    return cand


def deduplicate_packet_items(
    pages: list[PageData],
    cfg: WorksheetConfig,
    categories_map: dict[str, list[Path]],
    seed_val: int = 2026,
) -> tuple[list[PageData], int]:
    """แก้โจทย์ซ้ำภายในหน้าเดียวกันทั้งหมดให้ไม่ซ้ำกัน แล้วคืนค่าชุดหน้าใหม่ + จำนวนข้อที่เปลี่ยน"""
    updated = copy.deepcopy(pages)
    pool = get_pool_for_categories(categories_map, cfg.selected_categories)
    rng = random.Random(int(seed_val) + 777)
    replaced_count = 0

    for p in updated:
        seen_sigs: set[str] = set()
        for idx, item in enumerate(p.items):
            sig = _item_signature_in_page(p, item)
            if sig is None:
                continue
            if sig in seen_sigs:
                new_item = _rebuild_single_item_non_duplicate(p, idx, cfg, pool, rng, seen_sigs)
                p.items[idx] = new_item
                new_sig = _item_signature_in_page(p, new_item)
                if new_sig:
                    seen_sigs.add(new_sig)
                replaced_count += 1
            else:
                seen_sigs.add(sig)

    return updated, replaced_count


def generate_single_page_data(
    page_num: int,
    topic: str,
    cfg: WorksheetConfig,
    pool: list[Path],
    rng: random.Random,
    variant_index: int = 0,
    secondary_topics: list[str] | None = None,
    ref_spec: Any = None,
) -> PageData:
    _ = secondary_topics
    base_title, base_inst, kind = TOPICS.get(
        topic,
        ("1. Counting & Cardinality (1–10)", "Count the pictures in each box and write the number.", "count_box"),
    )
    grade_tag = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])["grade_tag"]
    chosen_title_base = f"Math ({grade_tag}): {base_title}"
    chosen_inst = f"{base_inst} ({grade_tag})"

    use_ref = bool(getattr(cfg, "use_reference_layout", False) and ref_spec is not None)
    follow_pal = bool(getattr(cfg, "follow_reference_palette", False))

    if use_ref and follow_pal:
        accent, tint = _ref_palette_fallback(ref_spec)
    else:
        accent, tint = PALETTES[rng.randrange(len(PALETTES))]

    badge = pick_unique_sources(1, rng, pool)[0]
    low, high = _number_range(cfg, grade_tag)
    layout_id = rng.randint(0, 9999)

    title_variants = [
        chosen_title_base,
        f"{chosen_title_base} — Set {rng.randint(2, 9)}",
        f"{chosen_title_base} (Page {page_num})",
        f"{chosen_title_base} • {cfg.difficulty}",
    ]
    chosen_title = title_variants[rng.randrange(len(title_variants))] if variant_index > 0 else chosen_title_base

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

    seen_pairs: set[tuple] = set()

    if kind == "count_box":
        if use_ref:
            rows = int(getattr(ref_spec, "suggested_rows", 2) or 2)
            cols = int(getattr(ref_spec, "suggested_cols", 3) or 3)
            ans_zone = str(getattr(ref_spec, "answer_zone", "bottom") or "bottom")
        else:
            if grade_tag == "Pre-K" or cfg.difficulty == "Easy":
                grid_shapes = [(2, 2), (1, 4)]
            elif grade_tag == "Kindergarten":
                grid_shapes = [(2, 2), (2, 3), (3, 2)]
            else:
                grid_shapes = [(2, 3), (3, 3), (3, 4)]
            rows, cols = rng.choice(grid_shapes)
            ans_zone = "bottom"
        n = rows * cols
        srcs = pick_unique_sources(n, rng, pool)
        page.extra = {"rows": rows, "cols": cols, "box_flip": False, "answer_zone": ans_zone}
        used_counts: list[int] = []
        for i in range(n):
            cnt = rng.randint(low, high)
            if cnt in used_counts and (high - low + 1) >= n:
                cands = [k for k in range(low, high + 1) if k not in used_counts]
                if cands:
                    cnt = rng.choice(cands)
            used_counts.append(cnt)
            page.items.append({"idx": i + 1, "src": srcs[i], "count": cnt, "answer": str(cnt)})

    elif kind == "compare_sym":
        rows = _row_count_for_grade_and_diff(cfg, grade_tag, default_even=4, default_odd=5, variant_index=variant_index, rng=rng)
        srcs = pick_unique_sources(rows * 2, rng, pool)
        for i in range(rows):
            ln, rn = rng.randint(low, high), rng.randint(low, high)
            for _ in range(15):
                if (ln, rn) not in seen_pairs:
                    break
                ln, rn = rng.randint(low, high), rng.randint(low, high)
            seen_pairs.add((ln, rn))
            if rng.random() < 0.25 and ln == rn:
                sym = "="
            else:
                sym = ">" if ln > rn else ("<" if ln < rn else "=")
            page.items.append({
                "idx": i + 1,
                "left_src": srcs[2 * i],
                "right_src": srcs[2 * i + 1],
                "left_n": ln,
                "right_n": rn,
                "answer": sym,
            })

    elif kind == "match_num":
        rows = _row_count_for_grade_and_diff(cfg, grade_tag, default_even=4, default_odd=5, variant_index=variant_index, rng=rng)
        srcs = pick_unique_sources(rows, rng, pool)
        pool_nums = list(range(low, max(high, low + rows + 2) + 1))
        true_nums = rng.sample(pool_nums, min(rows, len(pool_nums)))
        right_nums = list(true_nums)
        while len(right_nums) > 1 and right_nums == true_nums:
            rng.shuffle(right_nums)
        page.extra = {"right_nums": right_nums}
        for i in range(rows):
            page.items.append({
                "idx": i + 1,
                "src": srcs[i],
                "count": true_nums[i],
                "answer": str(true_nums[i]),
            })

    elif kind in ("pick_max", "pick_min"):
        rows = _row_count_for_grade_and_diff(cfg, grade_tag, default_even=4, default_odd=5, variant_index=variant_index, rng=rng)
        srcs = pick_unique_sources(rows * 2, rng, pool)
        for i in range(rows):
            a, b = rng.sample(range(low, max(high, low + 4) + 1), 2)
            for _ in range(15):
                if (a, b) not in seen_pairs and (b, a) not in seen_pairs:
                    break
                a, b = rng.sample(range(low, max(high, low + 4) + 1), 2)
            seen_pairs.add((a, b))
            ans = max(a, b) if kind == "pick_max" else min(a, b)
            page.items.append({
                "idx": i + 1,
                "ask_max": kind == "pick_max",
                "left_src": srcs[2 * i],
                "right_src": srcs[2 * i + 1],
                "left_n": a,
                "right_n": b,
                "answer": str(ans),
            })

    elif kind in ("add_row", "sub_row", "double_add"):
        max_sum = 5 if grade_tag == "Pre-K" else (10 if grade_tag == "Kindergarten" else min(25, GRADE_LEVELS[cfg.grade_level]["max_add"]))
        num_q = 10
        srcs = pick_unique_sources(num_q, rng, pool)
        recent_rems: list[int] = []
        for i in range(num_q):
            if kind == "sub_row":
                total = rng.randint(3, max_sum)
                take = rng.randint(1, max(1, total - 1))
                rem = total - take
                for _ in range(20):
                    if (total, take) not in seen_pairs and (rem not in recent_rems or max_sum < 5):
                        break
                    total = rng.randint(3, max_sum)
                    take = rng.randint(1, max(1, total - 1))
                    rem = total - take
                seen_pairs.add((total, take))
                recent_rems = (recent_rems + [rem])[-3:]
                page.items.append({
                    "idx": i + 1,
                    "src": srcs[i],
                    "op_sym": "-",
                    "left_n": total,
                    "right_n": take,
                    "answer": str(rem),
                })
            elif kind == "double_add":
                half_cap = max(2, max_sum // 2)
                a = rng.randint(1, half_cap)
                for _ in range(20):
                    if (a, a) not in seen_pairs:
                        break
                    a = rng.randint(1, half_cap)
                seen_pairs.add((a, a))
                page.items.append({
                    "idx": i + 1,
                    "src": srcs[i],
                    "op_sym": "+",
                    "left_n": a,
                    "right_n": a,
                    "answer": str(a * 2),
                })
            else:
                a = rng.randint(1, max(1, max_sum - 1))
                b = rng.randint(1, max(1, max_sum - a))
                for _ in range(20):
                    if (a, b) not in seen_pairs:
                        break
                    a = rng.randint(1, max(1, max_sum - 1))
                    b = rng.randint(1, max(1, max_sum - a))
                seen_pairs.add((a, b))
                page.items.append({
                    "idx": i + 1,
                    "src": srcs[i],
                    "op_sym": "+",
                    "left_n": a,
                    "right_n": b,
                    "answer": str(a + b),
                })

    elif kind == "pattern_abc":
        rows = _row_count_for_grade_and_diff(cfg, grade_tag, default_even=4, default_odd=5, variant_index=variant_index, rng=rng)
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
            page.items.append({
                "idx": i + 1,
                "seq": seq,
                "choices": choices,
                "correct_idx": c_idx,
                "answer": f"{labels[c_idx]} ({_clean_label(correct[0])[:8]})",
            })

    elif kind == "value_grid":
        srcs = pick_unique_sources(3, rng, pool)
        max_val = 3 if grade_tag == "Pre-K" else (6 if grade_tag == "Kindergarten" else 9)
        vals = rng.sample(range(1, max(4, max_val + 1)), 3)
        legend = [{"src": srcs[k], "val": vals[k]} for k in range(3)]
        page.extra = {"legend": legend}
        num_q = 4 if grade_tag == "Pre-K" else 6
        for idx in range(num_q):
            l1, l2 = rng.sample(legend, 2)
            is_add = True if grade_tag == "Pre-K" else rng.choice([True, False])
            if not is_add and l1["val"] < l2["val"]:
                l1, l2 = l2, l1
            p_key = (l1["src"][0], l2["src"][0], "+" if is_add else "-")
            if p_key in seen_pairs and grade_tag != "Pre-K":
                is_add = not is_add
                if not is_add and l1["val"] < l2["val"]:
                    l1, l2 = l2, l1
                p_key = (l1["src"][0], l2["src"][0], "+" if is_add else "-")
            seen_pairs.add(p_key)
            ans = (l1["val"] + l2["val"]) if is_add else (l1["val"] - l2["val"])
            page.items.append({
                "idx": idx + 1,
                "left_src": l1["src"],
                "right_src": l2["src"],
                "op": "+" if is_add else "-",
                "answer": str(ans),
            })

    elif kind == "match_pair":
        rows = _row_count_for_grade_and_diff(cfg, grade_tag, default_even=4, default_odd=5, variant_index=variant_index, rng=rng)
        left_srcs = pick_unique_sources(rows, rng, pool)
        right_srcs = list(left_srcs)
        while len(right_srcs) > 1 and right_srcs == left_srcs:
            rng.shuffle(right_srcs)
        page.extra = {"right_srcs": right_srcs}
        for i in range(rows):
            target_pos = right_srcs.index(left_srcs[i])
            page.items.append({
                "idx": i + 1,
                "src": left_srcs[i],
                "match_idx": target_pos,
                "answer": f"{i + 1}->{target_pos + 1}",
            })

    else:
        rows = 12 if kind in (
            "missing_before",
            "missing_after",
            "missing_add_part",
            "missing_sub_part",
            "num_step_add",
            "num_step_sub",
            "step_one_more",
            "step_one_less",
        ) else 10
        srcs = pick_unique_sources(rows, rng, pool)
        for i in range(rows):
            item_obj = _build_expr_item(kind, i + 1, srcs[i], low, high, grade_tag, rng)
            tok_key = tuple(v for _, v in item_obj.get("tokens", []))
            for _ in range(18):
                if tok_key not in seen_pairs:
                    break
                item_obj = _build_expr_item(kind, i + 1, srcs[i], low, high, grade_tag, rng)
                tok_key = tuple(v for _, v in item_obj.get("tokens", []))
            seen_pairs.add(tok_key)
            page.items.append(item_obj)

    return page


def generate_packet_data(
    cfg: WorksheetConfig,
    categories_map: dict[str, list[Path]],
    ref_spec: Any = None,
) -> list[PageData]:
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

    return [
        generate_single_page_data(
            p_idx + 1,
            topic_seq[p_idx][0],
            cfg,
            pool,
            rng,
            variant_index=topic_seq[p_idx][1],
            secondary_topics=[t for t in active_topics if t != topic_seq[p_idx][0]],
            ref_spec=ref_spec,
        )
        for p_idx in range(total_pages)
    ]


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
            ptype = idx % 2
            seq, correct = ([a, b, a, b], a) if ptype == 0 else ([a, a, b, a], a)
            choices = [a, b, c_dist]
            rng.shuffle(choices)
            c_idx = choices.index(correct)
            it["seq"] = seq
            it["choices"] = choices
            it["correct_idx"] = c_idx
            it["answer"] = f"{labels[c_idx]} ({_clean_label(correct[0])[:8]})"
    elif kind == "value_grid":
        legend = updated.extra.get("legend", [])
        srcs = pick_unique_sources(max(3, len(legend)), rng, pool)
        for k, l_item in enumerate(legend):
            l_item["src"] = srcs[k]
        for idx, it in enumerate(updated.items):
            if legend:
                l1 = legend[idx % len(legend)]
                l2 = legend[(idx + 1) % len(legend)]
                it["left_src"] = l1["src"]
                it["right_src"] = l2["src"]
    elif kind == "match_pair":
        left_srcs = pick_unique_sources(len(updated.items), rng, pool)
        right_srcs = list(left_srcs)
        rng.shuffle(right_srcs)
        updated.extra["right_srcs"] = right_srcs
        for idx, it in enumerate(updated.items):
            it["src"] = left_srcs[idx]
            it["match_idx"] = right_srcs.index(left_srcs[idx])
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
    ref_spec: Any = None,
) -> tuple[list[PageData], str]:
    updated = copy.deepcopy(pages)
    if page_num < 1 or page_num > len(updated):
        return updated, f"ไม่พบหน้าที่ {page_num}"

    target_page = updated[page_num - 1]
    pool = get_pool_for_categories(categories_map, cfg.selected_categories)
    rng = random.Random(random.randint(1, 999999))

    if action_type == "เปลี่ยนหัวข้อหน้านี้ (Title)":
        if custom_text.strip():
            target_page.title = custom_text.strip()
            return updated, f"เปลี่ยนหัวข้อหน้า {page_num} เป็น '{target_page.title}' แล้ว"

    if action_type == "เปลี่ยนคำสั่งหน้านี้ (Instruction)":
        if custom_text.strip():
            target_page.instruction = custom_text.strip()
            return updated, f"เปลี่ยนคำสั่งหน้า {page_num} เรียบร้อยแล้ว"

    if action_type == "สุ่มหน้านี้ใหม่ทั้งหมด (Regenerate Page)":
        new_p = generate_single_page_data(
            page_num,
            target_page.topic,
            cfg,
            pool,
            rng,
            variant_index=page_num,
            ref_spec=ref_spec,
        )
        updated[page_num - 1] = new_p
        return updated, f"สุ่มโจทย์และรูปภาพหน้า {page_num} ใหม่ทั้งหน้าแล้ว"

    if item_num < 1 or item_num > len(target_page.items):
        return updated, f"หน้า {page_num} มีทั้งหมด {len(target_page.items)} ข้อ กรุณาระบุข้อ 1-{len(target_page.items)}"

    item = target_page.items[item_num - 1]
    kind = target_page.format_kind

    if action_type == "สุ่มรูปภาพข้อนี้ใหม่ (Change Picture)":
        new_srcs = pick_unique_sources(3, rng, pool)
        if "src" in item:
            item["src"] = new_srcs[0]
        if kind == "sub_row":
            item["left_src"] = new_srcs[0]
            item["right_src"] = new_srcs[0]
        else:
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
        return updated, f"เปลี่ยนรูปภาพหน้า {page_num} ข้อ {item_num} แล้ว"

    a_val = max(1, min(25, int(num_a or 1)))
    b_val = max(1, min(25, int(num_b or 1)))

    if kind in ("count_box", "match_num"):
        item["count"] = a_val
        item["answer"] = str(a_val)
        if kind == "match_num":
            target_page.extra["right_nums"] = [it["count"] for it in target_page.items]
            rng.shuffle(target_page.extra["right_nums"])
        return updated, f"แก้จำนวนหน้า {page_num} ข้อ {item_num} เป็น {a_val} แล้ว"

    if kind == "compare_sym":
        item["left_n"] = a_val
        item["right_n"] = b_val
        item["answer"] = ">" if a_val > b_val else ("<" if a_val < b_val else "=")
        return updated, f"แก้ข้อเปรียบเทียบหน้า {page_num} ข้อ {item_num} เป็น {a_val} กับ {b_val} ({item['answer']}) แล้ว"

    if kind in ("pick_max", "pick_min"):
        if a_val == b_val:
            b_val = a_val + 1 if a_val < 25 else a_val - 1
        item["left_n"] = a_val
        item["right_n"] = b_val
        ask_max = item.get("ask_max", target_page.extra.get("ask_max", kind == "pick_max"))
        item["answer"] = str(max(a_val, b_val) if ask_max else min(a_val, b_val))
        return updated, f"แก้หน้า {page_num} ข้อ {item_num} เป็น {a_val} กับ {b_val} (คำตอบ {item['answer']}) แล้ว"

    if kind in ("add_row", "sub_row", "double_add"):
        op_s = item.get("op_sym", "-" if kind == "sub_row" else "+")
        if op_s == "-":
            if a_val <= b_val:
                a_val = b_val + 1
            item["left_n"] = a_val
            item["right_n"] = b_val
            item["answer"] = str(a_val - b_val)
            return updated, f"แก้โจทย์ลบหน้า {page_num} ข้อ {item_num} เป็น {a_val} - {b_val} = {a_val - b_val} แล้ว"
        item["left_n"] = a_val
        item["right_n"] = b_val
        item["answer"] = str(a_val + b_val)
        return updated, f"แก้โจทย์บวกหน้า {page_num} ข้อ {item_num} เป็น {a_val} + {b_val} = {a_val + b_val} แล้ว"

    item["answer"] = str(a_val)
    return updated, f"อัปเดตหน้า {page_num} ข้อ {item_num} เรียบร้อยแล้ว"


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


def draw_animal_image(c: canvas.Canvas, src: tuple[str, str | None], x: float, y: float, w: float, h: float):
    if w <= 3 or h <= 3:
        return
    _, path_str = src
    if not path_str:
        draw_fallback_animal(c, x, y, w, h)
        return
    p = Path(path_str)
    if not p.exists():
        draw_fallback_animal(c, x, y, w, h)
        return
    try:
        reader = ImageReader(str(p))
        iw, ih = reader.getSize()
        if iw <= 0 or ih <= 0:
            draw_fallback_animal(c, x, y, w, h)
            return
        pad_x = max(1.0, w * 0.04)
        pad_y = max(1.0, h * 0.04)
        avail_w = max(2.0, w - 2 * pad_x)
        avail_h = max(2.0, h - 2 * pad_y)
        scale = min(avail_w / iw, avail_h / ih)
        dw = max(2.0, iw * scale)
        dh = max(2.0, ih * scale)
        dx = x + (w - dw) / 2.0
        dy = y + (h - dh) / 2.0
        c.drawImage(
            reader,
            dx,
            dy,
            width=dw,
            height=dh,
            mask="auto",
            preserveAspectRatio=True,
        )
    except Exception:
        draw_fallback_animal(c, x, y, w, h)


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
    return (5, 5)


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

    for idx in range(count):
        r, col = divmod(idx, cols)
        items_in_row = min(cols, count - r * cols)
        row_w = items_in_row * slot_w + max(0, items_in_row - 1) * gap_x
        row_x = x + (w - row_w) / 2.0
        ix = row_x + col * (slot_w + gap_x)
        iy = y + h - (r + 1) * slot_h - r * gap_y
        draw_animal_image(c, src, ix, iy, slot_w, slot_h)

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
    return page.layout_id % 4


def _fit_pdf_text(
    c: canvas.Canvas,
    txt: str,
    font_name: str,
    start_sz: float,
    min_sz: float,
    max_w: float,
) -> tuple[str, float]:
    sz = start_sz
    while sz > min_sz and c.stringWidth(txt, font_name, sz) > max_w:
        sz -= 0.5
    if c.stringWidth(txt, font_name, sz) <= max_w:
        return txt, sz
    trimmed = txt
    while len(trimmed) > 3 and c.stringWidth(trimmed + "...", font_name, sz) > max_w:
        trimmed = trimmed[:-1]
    return trimmed + "...", sz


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
    margin_bottom = 0.40 * inch
    content_w = page_w - 2 * margin_x

    c.saveState()
    mode = _resolve_frame_mode(page, cfg.frame_style)
    c.setStrokeColor(accent)
    frame_bottom = 20.0
    frame_h = page_h - 32.0
    if mode == 0:
        c.setLineWidth(2.0)
        c.roundRect(14, frame_bottom, page_w - 28, frame_h, radius=12, stroke=1, fill=0)
    elif mode == 1:
        c.setLineWidth(1.6)
        c.rect(14, frame_bottom, page_w - 28, frame_h, stroke=1, fill=0)
        c.setDash([5, 3])
        c.rect(18.5, frame_bottom + 4.5, page_w - 37, frame_h - 9, stroke=1, fill=0)
    elif mode == 2:
        c.setLineWidth(2.2)
        c.roundRect(16, frame_bottom, page_w - 32, frame_h, radius=16, stroke=1, fill=0)
    else:
        c.setFillColor(accent)
        c.rect(14, page_h - 18, page_w - 28, 6, stroke=1, fill=1)
        c.rect(14, frame_bottom, page_w - 28, 6, stroke=1, fill=1)
        c.setLineWidth(1.1)
        c.line(14, frame_bottom + 6, 14, page_h - 18)
        c.line(page_w - 14, frame_bottom + 6, page_w - 14, page_h - 18)
    c.restoreState()

    header_h = 52.0
    hy = page_h - margin_top
    c.saveState()
    c.setStrokeColor(accent)
    c.setFillColor(tint)
    c.setLineWidth(1.2)
    c.roundRect(margin_x, hy - header_h, content_w, header_h, radius=8, stroke=1, fill=1)

    if is_answer_overlay:
        raw_title = f"[ANSWER KEY — Page {page.page_num}] {page.title}"
        init_sz = 12.5 if len(raw_title) > 54 else 14.0
    else:
        raw_title = page.title
        init_sz = 14.5 if len(raw_title) > 42 else 16.5

    display_title, title_font_sz = _fit_pdf_text(
        c, raw_title, font_name, start_sz=init_sz, min_sz=10.0, max_w=content_w - 24.0
    )
    c.setFillColor(accent)
    c.setFont(font_name, title_font_sz)
    c.drawCentredString(margin_x + content_w / 2.0, hy - 21, display_title)

    c.setFillColor(colors.HexColor("#1E293B"))
    sub_font = "Helvetica-Bold" if is_answer_overlay else "Helvetica"
    sub_line = (
        f"Answer Key for Worksheet Page {page.page_num} of {total_pages}  •  {cfg.grade_level}"
        if is_answer_overlay
        else "Name: _____________________________     Date: ___________________"
    )
    fit_sub, sub_sz = _fit_pdf_text(c, sub_line, sub_font, start_sz=9.0, min_sz=7.5, max_w=content_w - 24.0)
    c.setFont(sub_font, sub_sz)
    c.drawCentredString(margin_x + content_w / 2.0, hy - header_h + 9, fit_sub)
    c.restoreState()

    inst_h = 24.0
    iy = hy - header_h - 5.0
    c.saveState()
    c.setStrokeColor(accent)
    c.setFillColor(colors.white)
    c.setLineWidth(1.0)
    c.roundRect(margin_x, iy - inst_h, content_w, inst_h, radius=6, stroke=1, fill=1)
    draw_animal_image(c, page.badge_src, margin_x + 6, iy - inst_h + 2, inst_h - 4, inst_h - 4)
    c.setFillColor(colors.HexColor("#0F172A"))
    inst_x = margin_x + inst_h + 4
    inst_max_w = max(40.0, (margin_x + content_w - 8.0) - inst_x)
    fit_inst, inst_sz = _fit_pdf_text(c, page.instruction, "Helvetica-Bold", start_sz=8.8, min_sz=7.2, max_w=inst_max_w)
    c.setFont("Helvetica-Bold", inst_sz)
    c.drawString(inst_x, iy - inst_h / 2.0 - 3.0, fit_inst)
    c.restoreState()

    c.saveState()
    c.setFillColor(colors.HexColor("#DC2626") if is_answer_overlay else colors.HexColor("#475569"))
    foot_font = "Helvetica-Bold" if is_answer_overlay else "Helvetica"
    footer_str = (
        f"ANSWER KEY — Page {page.page_num} of {total_pages}  •  {cfg.grade_level}  •  {cfg.difficulty}"
        if is_answer_overlay
        else f"Page {page.page_num} of {total_pages}  •  {cfg.grade_level}  •  {cfg.difficulty}"
    )
    fit_foot, foot_sz = _fit_pdf_text(c, footer_str, foot_font, start_sz=8.5, min_sz=7.0, max_w=content_w)
    c.setFont(foot_font, foot_sz)
    c.drawCentredString(page_w / 2.0, 9.0, fit_foot)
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
        ans_zone = page.extra.get("answer_zone", "bottom")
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

            if ans_zone == "right" and cw > 150:
                bw = min(56.0, cw * 0.24)
                bh = min(32.0, max(22.0, ch * 0.28))
                bx = cx + cw - bw - 10.0
                by = cy + (ch - bh) / 2.0 - 2.0
                draw_answer_box(c, bx, by, bw, bh, accent, "Answer", overlay_answer=item["answer"] if is_answer_overlay else None)
                draw_animal_cluster(
                    c,
                    item["src"],
                    cx + 8,
                    cy + 6,
                    max(24.0, (bx - 10.0) - (cx + 8)),
                    max(18.0, ch - 22),
                    item["count"],
                    jitter_seed=page.layout_id + idx,
                )
            else:
                bw = min(68.0, cw * 0.46)
                bh = min(28.0, max(20.0, ch * 0.17))
                bx = cx + (cw - bw) / 2.0
                by = cy + 5.0
                draw_answer_box(c, bx, by, bw, bh, accent, "Answer", overlay_answer=item["answer"] if is_answer_overlay else None)
                img_top = cy + ch - 16.0
                img_bot = cy + 5.0 + bh + 12.0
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
        rows = len(page.items)
        gap = 6.5
        rh = (h - gap * (rows - 1)) / rows
        for idx, item in enumerate(page.items):
            ry = top_y - (idx + 1) * rh - idx * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.3)
            c.roundRect(x, ry, w, rh, radius=9, stroke=1, fill=1)

            box_sz = min(38.0, rh * 0.38)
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
        rows = len(page.items)
        right_nums = page.extra.get("right_nums", [it["count"] for it in page.items])
        gap = 6.5
        rh = (h - gap * (rows - 1)) / rows
        left_w = w * 0.65
        right_w = w * 0.17
        num_box_h = min(54.0, rh * 0.60)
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
        rows = len(page.items)
        gap = 5.5
        rh = (h - gap * max(0, rows - 1)) / max(1, rows)
        for idx, item in enumerate(page.items):
            ry = top_y - (idx + 1) * rh - idx * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.3)
            c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)

            ans_bw = 62.0
            ans_bh = min(26.0, max(18.0, rh * 0.23))
            ans_bx = x + w - ans_bw - 10.0
            ans_by = ry + (rh - ans_bh) / 2.0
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

            prompt_h = 14.0
            img_bot = ry + prompt_h + 5.0
            img_top = ry + rh - 5.0
            img_h = max(14.0, img_top - img_bot)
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
            c.drawString(x + 10.0, ry + 4.5, prompt_txt)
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
        rows = len(page.items)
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
                draw_animal_image(c, src, sx, ry + 7, slot_w, max(18.0, rh - 14))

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
                draw_animal_image(c, c_src, cx + 3, cy + 3, max(10.0, ch_w - 6), max(12.0, ch_h - 13))
            c.restoreState()

    elif kind == "value_grid":
        legend = page.extra.get("legend", [])
        legend_h = 56.0
        legend_y = top_y - legend_h
        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(tint)
        c.setLineWidth(1.3)
        c.roundRect(x, legend_y, w, legend_h, radius=8, stroke=1, fill=1)
        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 8.5)
        c.drawString(x + 12, legend_y + legend_h - 12, "Picture Value Key:")

        n_leg = max(1, len(legend))
        inner_leg_w = w - 24.0
        col_w = inner_leg_w / n_leg
        for idx, l_item in enumerate(legend):
            lx = x + 12.0 + idx * col_w
            pic_box_sz = 30.0
            pic_y = legend_y + 4.0
            draw_animal_image(c, l_item["src"], lx + 4.0, pic_y, pic_box_sz, pic_box_sz)
            c.setFillColor(colors.HexColor("#0F172A"))
            c.setFont("Helvetica-Bold", 12.5)
            c.drawString(lx + pic_box_sz + 12.0, pic_y + 9.0, f"= {l_item['val']}")
        c.restoreState()

        grid_top = legend_y - 7.0
        grid_bot = top_y - h
        grid_h = max(72.0, grid_top - grid_bot)
        n_q = len(page.items)
        cols = 2
        rows = max(1, math.ceil(n_q / cols))
        gap_x = 12.0
        gap_y = 6.5
        cw = (w - gap_x * (cols - 1)) / cols
        ch = (grid_h - gap_y * (rows - 1)) / rows

        for idx, item in enumerate(page.items):
            r, col = divmod(idx, cols)
            cx = x + col * (cw + gap_x)
            cy = grid_top - (r + 1) * ch - r * gap_y
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white)
            c.setLineWidth(1.2)
            c.roundRect(cx, cy, cw, ch, radius=8, stroke=1, fill=1)

            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 9.0)
            c.drawString(cx + 8, cy + ch - 12, f"{item['idx']}.")

            bw = 42.0
            bh = min(24.0, max(18.0, ch * 0.34))
            bx = cx + cw - bw - 8.0
            by = cy + (ch - bh) / 2.0 - 2.0
            draw_answer_box(
                c,
                bx,
                by,
                bw,
                bh,
                accent,
                "Value",
                overlay_answer=item["answer"] if is_answer_overlay else None,
            )

            eq_x = bx - 10.0
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 12.0)
            c.drawCentredString(eq_x, cy + ch / 2.0 - 6, "=")

            left_bound = cx + 22.0
            right_bound = eq_x - 8.0
            avail_eq_w = max(44.0, right_bound - left_bound)
            op_w = 14.0
            pic_w = max(18.0, (avail_eq_w - op_w) / 2.0)
            pic_h = max(22.0, min(ch - 18.0, 38.0))
            pic_y = cy + (ch - pic_h) / 2.0 - 2.0

            draw_animal_image(c, item["left_src"], left_bound, pic_y, pic_w, pic_h)
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 12.0)
            c.drawCentredString(left_bound + pic_w + op_w / 2.0, cy + ch / 2.0 - 6, item["op"])
            draw_animal_image(c, item["right_src"], left_bound + pic_w + op_w, pic_y, pic_w, pic_h)
            c.restoreState()

    elif kind == "match_pair":
        rows = len(page.items)
        right_srcs = page.extra.get("right_srcs", [it["src"] for it in page.items])
        gap = 6.5
        rh = (h - gap * (rows - 1)) / rows
        side_w = w * 0.37
        for idx, item in enumerate(page.items):
            ry = top_y - (idx + 1) * rh - idx * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.2)
            c.roundRect(x, ry, side_w, rh, radius=8, stroke=1, fill=1)
            draw_animal_image(c, item["src"], x + 6, ry + 5, side_w - 12, max(18.0, rh - 10))

            rx = x + w - side_w
            c.roundRect(rx, ry, side_w, rh, radius=8, stroke=1, fill=1)
            draw_animal_image(c, right_srcs[idx], rx + 6, ry + 5, side_w - 12, max(18.0, rh - 10))

            left_dot_x = x + side_w + 13
            left_dot_y = ry + rh / 2.0
            c.setFillColor(accent)
            c.circle(left_dot_x, left_dot_y, 4.0, stroke=1, fill=1)

            if is_answer_overlay:
                m_row = item.get("match_idx", idx)
                m_ry = top_y - (m_row + 1) * rh - m_row * gap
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
    c.setTitle(f"Math Worksheets - {cfg.grade_level}")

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
    width: int = 3,
):
    x, y = xy
    for dx in range(-width, width + 1):
        for dy in range(-width, width + 1):
            if dx != 0 or dy != 0:
                draw.text((x + dx, y + dy), text, font=font, fill=outline)
    draw.text((x, y), text, font=font, fill=fill)


def _fit_font_to_width(text: str, max_width: int, start_size: int, bold: bool = True):
    sz = start_size
    while sz >= 24:
        f = _load_pil_font(sz, bold=bold)
        bbox = f.getbbox(text)
        tw = bbox[2] - bbox[0]
        if tw <= max_width:
            return f
        sz -= 4
    return _load_pil_font(24, bold=bold)


def render_square_cover_png(
    cfg: WorksheetConfig,
    pages: list[PageData],
    worksheet_png_pages: list[bytes],
    categories_map: dict[str, list[Path]],
    size_px: int = 1200,
    cover_plan: Any = None,
) -> bytes:
    bg_top = getattr(cover_plan, "bg_top_rgb", (146, 218, 128))
    bg_bot = getattr(cover_plan, "bg_bot_rgb", (104, 190, 96))
    ink_dark = (22, 36, 48)
    teal_title = getattr(cover_plan, "accent_rgb", (9, 126, 122))
    crimson_badge = (214, 38, 62)
    amber_badge = (250, 196, 25)
    white = (255, 255, 255)

    cover = Image.new("RGB", (size_px, size_px), bg_top)
    draw = ImageDraw.Draw(cover)

    for y in range(size_px):
        t = y / max(1, size_px - 1)
        col = tuple(int(bg_top[i] * (1 - t) + bg_bot[i] * t) for i in range(3))
        draw.line([(0, y), (size_px, y)], fill=col)

    cx0, cy0 = size_px // 2, 560
    for ray_i in range(12):
        ang = math.radians(ray_i * 30 + 10)
        x_end = int(cx0 + math.cos(ang) * 1200)
        y_end = int(cy0 + math.sin(ang) * 1200)
        x_end2 = int(cx0 + math.cos(ang + 0.14) * 1200)
        y_end2 = int(cy0 + math.sin(ang + 0.14) * 1200)
        draw.polygon([(cx0, cy0), (x_end, y_end), (x_end2, y_end2)], fill=(168, 232, 148))

    grade_short = GRADE_LEVELS.get(cfg.grade_level, {}).get("grade_tag", cfg.grade_level)
    line1_text = getattr(cover_plan, "headline", None) or f"{grade_short} Math"
    line2_text = getattr(cover_plan, "subheadline", None) or f"{cfg.difficulty} Skill Pack"
    badge_label = getattr(cover_plan, "badge_text", None) or "NO PREP"

    font_line1 = _fit_font_to_width(line1_text, max_width=760, start_size=64, bold=True)
    font_line2 = _fit_font_to_width(line2_text, max_width=760, start_size=46, bold=True)

    _draw_outlined_text(draw, (48, 28), line1_text, font_line1, teal_title, white, width=3)
    _draw_outlined_text(draw, (48, 102), line2_text, font_line2, ink_dark, white, width=3)

    badge_box = [48, 168, 410, 284]
    draw.rounded_rectangle(badge_box, radius=20, fill=amber_badge, outline=white, width=5)
    font_noprep = _fit_font_to_width(badge_label, max_width=310, start_size=28, bold=True)
    font_printable = _load_pil_font(28, bold=True)
    draw.text((72, 182), badge_label, fill=crimson_badge, font=font_noprep)
    draw.text((72, 228), "PRINTABLE", fill=ink_dark, font=font_printable)

    ws_only_count = len(pages)
    avail_ws_pngs = worksheet_png_pages[:ws_only_count] if ws_only_count > 0 else worksheet_png_pages

    card_positions = [
        (0, -6.0, 245, 595),
        (1, 0.0, 595, 565),
        (2, 6.0, 945, 595),
    ]
    for p_idx, angle_deg, px_center, py_center in card_positions:
        if p_idx < len(avail_ws_pngs):
            pg_img = Image.open(io.BytesIO(avail_ws_pngs[p_idx])).convert("RGBA")
            pg_img.thumbnail((290, 395))
            framed = Image.new("RGBA", (pg_img.width + 12, pg_img.height + 12), (255, 255, 255, 255))
            framed.paste(pg_img, (6, 6), pg_img)
            rot = framed.rotate(angle_deg, expand=True, resample=Image.Resampling.BICUBIC)
            rx = int(px_center - rot.width // 2)
            ry = int(py_center - rot.height // 2)
            cover.paste(rot, (rx, ry), rot)

    pg_badge = [885, 865, 1152, 1015]
    draw.rounded_rectangle(pg_badge, radius=22, fill=crimson_badge, outline=white, width=5)
    pg_str = str(len(pages))
    font_pages_num = _fit_font_to_width(pg_str, max_width=210, start_size=44, bold=True)
    font_pages_lbl = _load_pil_font(24, bold=True)
    num_bbox = font_pages_num.getbbox(pg_str)
    num_w = num_bbox[2] - num_bbox[0]
    badge_cx = (885 + 1152) // 2
    draw.text((badge_cx - num_w // 2, 882), pg_str, fill=white, font=font_pages_num)
    lbl_bbox = font_pages_lbl.getbbox("PAGES")
    lbl_w = lbl_bbox[2] - lbl_bbox[0]
    draw.text((badge_cx - lbl_w // 2, 948), "PAGES", fill=(254, 240, 138), font=font_pages_lbl)

    font_brand = _fit_font_to_width("Happy Paws Learning", max_width=660, start_size=40, bold=True)
    _draw_outlined_text(draw, (48, 1118), "Happy Paws Learning", font_brand, teal_title, white, width=3)

    pool = get_pool_for_categories(categories_map, cfg.selected_categories)
    if pool:
        try:
            st_img = Image.open(pool[-1]).convert("RGBA")
            st_img.thumbnail((165, 165))
            cover.paste(
                st_img,
                (size_px - st_img.width - 42, size_px - st_img.height - 22),
                st_img if st_img.mode == "RGBA" else None,
            )
        except Exception:
            pass

    out_buf = io.BytesIO()
    cover.save(out_buf, format="PNG", optimize=True)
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
        topics_bullet += f"\n• ...and {len(topic_names) - 15} more varied math skills"

    title = (
        f"{grade_tag} Math No Prep Printable Worksheets | {len(pages)} Pages {cfg.difficulty} "
        f"(Varied Layouts + Answer Key)"
    )[:100]

    tags = ", ".join([
        "no prep printable",
        f"{grade_tag.lower()} math",
        f"{grade_tag.lower()} worksheets",
        "math worksheets",
        "printable worksheets",
        "morning work",
        "math centers",
        "homeschool math",
        "answer key included",
        cfg.difficulty.lower(),
    ])

    description = f"""Save time with these No Prep Printable {grade_tag} Math Worksheets ({len(pages)} worksheet pages, {cfg.difficulty} level) plus a full Answer Key overlaid directly on matching worksheet pages, formatted on standard 8.5" x 11" pages!

WHAT IS INCLUDED ({len(pages)} WORKSHEET PAGES + ANSWER KEY):
{topics_bullet}
• Matching Answer Key pages showing answers right on the worksheet layout

KEY FEATURES:
• No prep printable — just print and go on 8.5" x 11" US Letter paper
• Varied layouts and fresh math problem sets across pages with overflow-safe image grids
• Selectable frames, fonts, and reference-layout support with real-time preview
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
    with zipfile.ZipFile(zbuf, "w", zipfile.ZIP_DEFLATED) as zf:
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
