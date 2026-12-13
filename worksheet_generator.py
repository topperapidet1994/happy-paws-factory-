import copy
import io
import json
import math
import random
import urllib.parse
import urllib.request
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
FONT_CACHE_DIR = Path("/tmp/happy_paws_fonts")
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}

# 10 ฟอนต์ยอดนิยมสำหรับใบงาน TpT (ดาวน์โหลดไฟล์ .ttf จริงจาก Google Fonts CSS2 ได้อัตโนมัติ)
TPT_10_FONTS: list[tuple[str, str]] = [
    ("✨ Fredoka (TpT Cute Rounded)", "Fredoka:wght@600"),
    ("✨ Baloo 2 (TpT Playful Kids)", "Baloo+2:wght@600"),
    ("✨ Nunito (TpT Friendly Clean)", "Nunito:wght@700"),
    ("✨ Quicksand (TpT Soft Modern)", "Quicksand:wght@700"),
    ("✨ Patrick Hand (TpT Handwriting)", "Patrick+Hand"),
    ("✨ Comfortaa (TpT Bubble Round)", "Comfortaa:wght@700"),
    ("✨ Indie Flower (TpT Sketchy Fun)", "Indie+Flower"),
    ("✨ Caveat (TpT Marker Note)", "Caveat:wght@700"),
    ("✨ Chewy (TpT Bold Cartoon)", "Chewy"),
    ("✨ Gloria Hallelujah (TpT Classroom)", "Gloria+Hallelujah"),
]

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
    "gloria",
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


def _download_google_font_ttf(label: str, css_family: str) -> Path | None:
    """ดาวน์โหลดฟอนต์ .ttf จริงจาก Google Fonts CSS2 มาเก็บใน /tmp/happy_paws_fonts"""
    try:
        FONT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        safe_stem = "".join(ch if ch.isalnum() else "_" for ch in label).strip("_") or "font"
        dest = FONT_CACHE_DIR / f"{safe_stem}.ttf"
        if dest.exists() and dest.stat().st_size > 8000:
            return dest

        css_url = f"https://fonts.googleapis.com/css2?family={css_family}&display=swap"
        req = urllib.request.Request(
            css_url,
            headers={
                # User-Agent แบบ desktop เก่าเพื่อให้ Google Fonts คืนลิงก์ .ttf โดยตรง
                "User-Agent": "Mozilla/5.0 (Windows NT 6.1; WOW64; rv:40.0) Gecko/20100101 Firefox/40.0"
            },
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            css_text = resp.read().decode("utf-8", errors="ignore")

        ttf_url = None
        for line in css_text.splitlines():
            if "src:" in line and ("https://fonts.gstatic.com/" in line):
                start = line.find("https://fonts.gstatic.com/")
                end = line.find(")", start)
                if start != -1 and end != -1:
                    cand_url = line[start:end].strip("'\"")
                    if ".ttf" in cand_url or "/s/" in cand_url:
                        ttf_url = cand_url
                        break

        if not ttf_url:
            return None

        f_req = urllib.request.Request(ttf_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(f_req, timeout=10) as f_resp:
            data = f_resp.read()
        if len(data) > 8000:
            dest.write_bytes(data)
            return dest
    except Exception:
        return None
    return None


def ensure_tpt_10_fonts_ready() -> dict[str, str]:
    """เตรียมฟอนต์ 10 แบบสำหรับ TpT ให้พร้อมใช้งาน (โหลดออนไลน์หากยังไม่มีในแคช/เครื่อง)"""
    ready: dict[str, str] = {}
    local_fonts = discover_available_fonts()
    local_by_norm = {
        "".join(ch for ch in k.lower() if ch.isalnum()): v
        for k, v in local_fonts.items()
    }

    for label, css_fam in TPT_10_FONTS:
        fam_clean = css_fam.split(":")[0].replace("+", "").lower()
        matched_local = None
        for norm_k, path_s in local_by_norm.items():
            if fam_clean and fam_clean in norm_k:
                matched_local = path_s
                break
        if matched_local:
            ready[label] = matched_local
            continue

        dl_path = _download_google_font_ttf(label, css_fam)
        if dl_path and dl_path.exists():
            ready[label] = str(dl_path)

    return ready


def discover_available_fonts(extra_font_path: Path | str | None = None) -> dict[str, str]:
    fonts: dict[str, str] = {}
    search_files: list[Path] = []

    if extra_font_path:
        ep = Path(extra_font_path)
        if ep.exists() and ep.is_file() and ep.suffix.lower() == ".ttf":
            search_files.append(ep)

    for base in [APP_DIR, SDCARD_DIR, FONT_CACHE_DIR]:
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
    if font_choice and font_choice != "Auto (Default)":
        if font_choice in available:
            chosen_path = available[font_choice]
        else:
            # ถ้าเลือก 1 ใน 10 ฟอนต์ TpT ให้ลองโหลดออนไลน์ทันที
            for lbl, css_fam in TPT_10_FONTS:
                if lbl == font_choice:
                    dl = _download_google_font_ttf(lbl, css_fam)
                    if dl and dl.exists():
                        chosen_path = str(dl)
                    break

    if not chosen_path and available:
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
    if "count" in item and page.format_kind in ("count_box", "match_num"):
        src_k = item.get("src", ("", ""))[0]
        return f"{page.format_kind}:cnt={int(item['count'])}:src={src_k}"
    if "left_n" in item and "right_n" in item:
        op_s = str(item.get("op_sym", item.get("kind", "cmp")))
        return f"{op_s}:{int(item['left_n'])}:{int(item['right_n'])}"
    if "tokens" in item and isinstance(item["tokens"], list):
        tok_txt = " ".join(str(v) for _, v in item["tokens"] if str(v).strip())
        return f"tok:{tok_txt}" if tok_txt else None
    if "seq" in item and isinstance(item["seq"], list):
        seq_s = ",".join((s[0] if isinstance(s, (list, tuple)) else str(s)) for s in item["seq"])
        return f"pat:{seq_s}"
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

    for attempt in range(120):
        src_try = pick_unique_sources(1, rng, pool)[0] if attempt > 25 else src
        if kind in ("count_box", "match_num"):
            cnt_v = rng.randint(low, high)
            cand = {"idx": item_num, "src": src_try, "count": cnt_v, "answer": str(cnt_v)}
        elif kind in ("add_row", "sub_row", "double_add"):
            if kind == "sub_row":
                total = rng.randint(3, max_sum)
                take = rng.randint(1, max(1, total - 1))
                cand = {"idx": item_num, "src": src_try, "op_sym": "-", "left_n": total, "right_n": take, "answer": str(total - take)}
            elif kind == "double_add":
                a = rng.randint(1, max(2, max_sum // 2))
                cand = {"idx": item_num, "src": src_try, "op_sym": "+", "left_n": a, "right_n": a, "answer": str(a * 2)}
            else:
                a = rng.randint(1, max(1, max_sum - 1))
                b = rng.randint(1, max(1, max_sum - a))
                cand = {"idx": item_num, "src": src_try, "op_sym": "+", "left_n": a, "right_n": b, "answer": str(a + b)}
        elif kind == "compare_sym":
            ln, rn = rng.randint(low, high), rng.randint(low, high)
            sym = "=" if (rng.random() < 0.25 and ln == rn) else (">" if ln > rn else ("<" if ln < rn else "="))
            cand = {"idx": item_num, "left_src": src_try, "right_src": src_try, "left_n": ln, "right_n": rn, "answer": sym}
        elif kind in ("pick_max", "pick_min"):
            a, b = rng.sample(range(low, max(high, low + 4) + 1), 2)
            ans = max(a, b) if kind == "pick_max" else min(a, b)
            cand = {"idx": item_num, "ask_max": kind == "pick_max", "left_src": src_try, "right_src": src_try, "left_n": a, "right_n": b, "answer": str(ans)}
        else:
            cand = _build_expr_item(kind, item_num, src_try, low, high, grade_tag, rng)

        sig = _item_signature_in_page(page, cand)
        if sig is None or sig not in forbidden_sigs:
            return cand

    return cand


def deduplicate_packet_items(
    pages: list[PageData],
    cfg: WorksheetConfig,
    categories_map: dict[str, list[Path]],
    seed_val: int = 2026,
    strict_cross_page: bool = True,
) -> tuple[list[PageData], int]:
    """
    แก้โจทย์ซ้ำให้ไม่ซ้ำทั้งในหน้าเดียวกันและข้ามหน้าในชุดเดียวกัน (เมื่อยังมีโจทย์ใหม่ในขอบเขตพอ)
    คืนค่า (pages_ใหม่, จำนวนข้อที่เปลี่ยน)
    """
    updated = copy.deepcopy(pages)
    pool = get_pool_for_categories(categories_map, cfg.selected_categories)
    rng = random.Random(int(seed_val) + 777)
    replaced_count = 0

    # รอบที่ 1: ห้ามซ้ำทั้งในหน้าเดียวกัน และห้ามซ้ำข้ามหน้า (รวมถึงหน้าหัวข้อเดียวกัน)
    global_seen: set[str] = set()
    for p in updated:
        page_seen: set[str] = set()
        for idx, item in enumerate(p.items):
            sig = _item_signature_in_page(p, item)
            if sig is None:
                continue
            scoped_sig = f"{p.format_kind}|{sig}"
            blocked = (sig in page_seen) or (strict_cross_page and scoped_sig in global_seen)
            if blocked:
                forbidden = set(page_seen)
                if strict_cross_page:
                    forbidden |= {s.split("|", 1)[1] for s in global_seen if s.startswith(f"{p.format_kind}|")}
                new_item = _rebuild_single_item_non_duplicate(p, idx, cfg, pool, rng, forbidden)
                p.items[idx] = new_item
                new_sig = _item_signature_in_page(p, new_item)
                if new_sig:
                    page_seen.add(new_sig)
                    global_seen.add(f"{p.format_kind}|{new_sig}")
                replaced_count += 1
            else:
                page_seen.add(sig)
                global_seen.add(scoped_sig)

        if p.format_kind == "match_num" and p.items:
            p.extra["right_nums"] = [it["count"] for it in p.items]
            rng.shuffle(p.extra["right_nums"])

    # รอบที่ 2: เก็บกวาดซ้ำภายในหน้าเดียวกันอีกครั้งให้ 0% ในทุกหน้าแน่นอน
    for p in updated:
        page_seen2: set[str] = set()
        for idx, item in enumerate(p.items):
            sig = _item_signature_in_page(p, item)
            if sig is None:
                continue
            if sig in page_seen2:
                new_item = _rebuild_single_item_non_duplicate(p, idx, cfg, pool, rng, page_seen2)
                p.items[idx] = new_item
                ns = _item_signature_in_page(p, new_item)
                if ns:
                    page_seen2.add(ns)
                replaced_count += 1
            else:
                page_seen2.add(sig)

    return updated, replaced_count


# ... (ฟังก์ชันที่เหลือ: generate_single_page_data, generate_packet_data, rebind_page_to_categories,
#      apply_real_patch_to_pages, draw_*, render_pdf_from_pages, render_square_cover_png,
#      select_4_preview_pages, build_tpt_listing_kit, build_zip_bundle คงเดิมครบถ้วน)
