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

SUBJECT_TOPICS: dict[str, dict[str, tuple[str, str]]] = {
    "Math": {
        "counting": ("Counting & Number Sense", "Count the pictures in each box and write the number."),
        "comparing": ("Comparing Numbers (>, <, =)", "Count both sides and write >, <, or = in the middle box."),
        "matching": ("Match Pictures to Numbers", "Count the pictures on the left and draw a line to the matching number."),
        "greater_less": ("Greater Than or Less Than", "Compare the two groups and write the requested number in the box."),
        "addition": ("Picture Addition", "Count and add both picture groups together, then write the sum."),
        "subtraction": ("Picture Subtraction", "Start with the first group, take away the second, and write what is left."),
        "pattern": ("Picture Patterns (Choose Picture)", "Look at the pattern and circle the picture choice (A, B, or C) that comes next."),
        "picture_value": ("Picture Value Grid", "Use the picture values at the top to solve each box."),
    },
    "Science": {
        "science_habitat": ("Animal & Nature Group Count", "Observe the picture groups and record the total count in each box."),
        "science_compare": ("Compare Nature Groups (>, <, =)", "Compare the two picture groups and write >, <, or = in the box."),
        "science_match": ("Match Specimens to Counts", "Count the pictures on the left and draw a line to the matching number."),
        "science_pattern": ("Nature Cycle Patterns (A, B, C)", "Follow the visual sequence and circle A, B, or C for what comes next."),
    },
    "SEL & Life Skills": {
        "sel_feelings": ("Feelings & Check-In Tally", "Count each picture set and write the number in the box."),
        "sel_compare": ("Compare Daily Habit Groups", "Compare both sides and write >, <, or = in the middle box."),
        "sel_pattern": ("Routine & Behavior Patterns", "Follow the visual sequence and circle A, B, or C for what comes next."),
        "sel_value": ("Kindness & Habit Value Grid", "Use the picture values at the top to solve each box."),
    },
}

TOPICS: dict[str, tuple[str, str]] = {}
for _subj_topics in SUBJECT_TOPICS.values():
    TOPICS.update(_subj_topics)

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


@dataclass
class WorksheetConfig:
    grade_level: str = "Kindergarten (Ages 5-6)"
    subject: str = "All Subjects (Mix & Match)"
    topic_choice: str = "ALL"
    difficulty: str = "Medium"
    selected_topics: list[str] = field(default_factory=lambda: list(TOPICS.keys()))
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
    title: str
    instruction: str
    layout_id: int
    accent_hex: str
    tint_hex: str
    badge_src: tuple[str, str | None]
    items: list[dict] = field(default_factory=list)
    extra: dict = field(default_factory=dict)


def get_topics_for_subject(subject: str) -> dict[str, tuple[str, str]]:
    if subject == "All Subjects (Mix & Match)" or subject not in SUBJECT_TOPICS:
        return dict(TOPICS)
    return dict(SUBJECT_TOPICS[subject])


def discover_available_fonts(extra_font_path: Path | str | None = None) -> dict[str, str]:
    fonts: dict[str, str] = {}
    search_files: list[Path] = []

    if extra_font_path:
        ep = Path(extra_font_path)
        if ep.exists() and ep.is_file():
            search_files.append(ep)

    for base in [APP_DIR, SDCARD_DIR]:
        for sub in [base, base / "fonts"]:
            if sub.exists() and sub.is_dir():
                for p in sorted(sub.rglob("*.ttf"), key=lambda x: x.name.lower()):
                    if p not in search_files:
                        search_files.append(p)

    for p in search_files:
        label = p.stem
        if label in fonts and str(fonts[label]) != str(p):
            label = f"{p.stem} ({p.parent.name})"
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


def _number_range(cfg: WorksheetConfig) -> tuple[int, int]:
    g = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])
    d = DIFFICULTY_PROFILES.get(cfg.difficulty, DIFFICULTY_PROFILES["Medium"])
    low = g["min_n"]
    if cfg.difficulty == "Easy":
        high = max(low + 2, int(round(g["max_n"] * d["scale"])))
    elif cfg.difficulty == "Challenge":
        high = max(low + 4, int(round(g["max_n"] * d["scale"])))
    else:
        high = max(low + 3, int(g["max_n"] * d["scale"]))
    return low, min(25, high)


def _row_count_for_grade_and_diff(
    cfg: WorksheetConfig,
    default_even: int = 4,
    default_odd: int = 5,
    variant_index: int = 0,
) -> int:
    grade_tag = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])["grade_tag"]
    if grade_tag == "Pre-K" or cfg.difficulty == "Easy":
        return 3 if (variant_index % 2 == 0) else 4
    if cfg.difficulty == "Challenge" or grade_tag in ("Grade 2", "Grade 3"):
        return 5 if (variant_index % 2 == 0) else 6
    return default_even if (variant_index % 2 == 0) else default_odd


def _subject_title_and_inst(topic: str, cfg: WorksheetConfig, rng: random.Random) -> tuple[str, str]:
    base_title, base_inst = TOPICS[topic]
    grade_tag = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])["grade_tag"]
    subj = cfg.subject

    if subj == "Science" or topic.startswith("science_"):
        if topic == "science_habitat":
            prompts = [
                f"Science Lab ({grade_tag}): Observe each group and record the specimen count.",
                f"Nature Observation ({grade_tag}): Count the organisms in each group carefully.",
            ]
            return f"Science: {base_title}", rng.choice(prompts)
        if topic == "science_compare":
            return (
                f"Science: {base_title}",
                f"Compare specimen counts ({grade_tag}): write >, <, or = in the center box.",
            )
        if topic == "science_match":
            return (
                f"Science: {base_title}",
                f"Match each specimen group on the left to its count ({grade_tag}).",
            )
        if topic == "science_pattern":
            return (
                f"Science: {base_title}",
                f"Observe the repeating nature cycle ({grade_tag}) and circle A, B, or C.",
            )

    if subj == "SEL & Life Skills" or topic.startswith("sel_"):
        if topic == "sel_feelings":
            return (
                f"SEL: {base_title}",
                f"Check-in count ({grade_tag}): count each feeling/mood set and write the number.",
            )
        if topic == "sel_compare":
            return (
                f"SEL: {base_title}",
                f"Compare habit sets ({grade_tag}): write >, <, or = in the middle box.",
            )
        if topic == "sel_pattern":
            return (
                f"SEL: {base_title}",
                f"Routine sequence ({grade_tag}): circle A, B, or C that comes next.",
            )
        if topic == "sel_value":
            return (
                f"SEL: {base_title}",
                f"Habit points ({grade_tag}): use the key at the top to solve each box.",
            )

    return base_title, base_inst


def generate_single_page_data(
    page_num: int,
    topic: str,
    cfg: WorksheetConfig,
    pool: list[Path],
    rng: random.Random,
    variant_index: int = 0,
) -> PageData:
    chosen_title_base, chosen_inst = _subject_title_and_inst(topic, cfg, rng)
    accent, tint = PALETTES[(page_num - 1 + variant_index + rng.randint(0, 3)) % len(PALETTES)]
    badge = pick_unique_sources(1, rng, pool)[0]
    low, high = _number_range(cfg)
    layout_id = page_num * 3 + variant_index + rng.randint(0, 5)

    title_variants = [
        chosen_title_base,
        f"{chosen_title_base} - Set {variant_index + 1}",
        f"{chosen_title_base} (Practice {page_num})",
        f"{chosen_title_base} - {cfg.difficulty}",
    ]
    chosen_title = title_variants[variant_index % len(title_variants)] if variant_index > 0 else chosen_title_base

    page = PageData(
        page_num=page_num,
        topic=topic,
        title=chosen_title,
        instruction=chosen_inst,
        layout_id=layout_id,
        accent_hex=accent,
        tint_hex=tint,
        badge_src=badge,
    )

    if topic in ("counting", "science_habitat", "sel_feelings"):
        if cfg.difficulty == "Easy":
            grid_shapes = [(2, 2), (2, 3), (1, 4)]
        elif cfg.difficulty == "Challenge":
            grid_shapes = [(3, 3), (3, 4), (4, 3)]
        else:
            grid_shapes = [(3, 3), (2, 4), (2, 3), (3, 2)]
        rows, cols = grid_shapes[(page_num + variant_index) % len(grid_shapes)]
        n = rows * cols
        srcs = pick_unique_sources(n, rng, pool)
        page.extra = {"rows": rows, "cols": cols}
        used_counts: list[int] = []
        for i in range(n):
            cnt = rng.randint(low, high)
            if cnt in used_counts and (high - low + 1) >= n:
                candidates = [k for k in range(low, high + 1) if k not in used_counts]
                if candidates:
                    cnt = rng.choice(candidates)
            used_counts.append(cnt)
            ans_str = f"{cnt}" if topic == "counting" else f"{cnt} ({srcs[i][0].replace('_', ' ')})"
            page.items.append({"idx": i + 1, "src": srcs[i], "count": cnt, "answer": ans_str[:10]})

    elif topic in ("comparing", "science_compare", "sel_compare"):
        rows = _row_count_for_grade_and_diff(cfg, default_even=4, default_odd=5, variant_index=page_num + variant_index)
        srcs = pick_unique_sources(rows * 2, rng, pool)
        for i in range(rows):
            ln = rng.randint(low, high)
            rn = rng.randint(low, high)
            if cfg.difficulty == "Easy" and ln == rn:
                rn = min(25, ln + 1)
            elif cfg.difficulty == "Challenge" and i == rows - 1:
                rn = ln
            elif i == 0 and ln == rn:
                rn = min(25, ln + 1)
            sym = ">" if ln > rn else ("<" if ln < rn else "=")
            page.items.append({
                "idx": i + 1,
                "left_src": srcs[2 * i],
                "right_src": srcs[2 * i + 1],
                "left_n": ln,
                "right_n": rn,
                "answer": sym,
            })

    elif topic in ("matching", "science_match"):
        rows = _row_count_for_grade_and_diff(cfg, default_even=4, default_odd=5, variant_index=page_num + variant_index + 1)
        srcs = pick_unique_sources(rows, rng, pool)
        pool_nums = list(range(low, max(high, low + rows + 2) + 1))
        true_nums = rng.sample(pool_nums, min(rows, len(pool_nums)))
        right_nums = list(true_nums)
        rng.shuffle(right_nums)
        page.extra = {"right_nums": right_nums}
        for i in range(rows):
            page.items.append({
                "idx": i + 1,
                "src": srcs[i],
                "count": true_nums[i],
                "answer": str(true_nums[i]),
            })

    elif topic == "greater_less":
        rows = _row_count_for_grade_and_diff(cfg, default_even=4, default_odd=5, variant_index=page_num + variant_index)
        srcs = pick_unique_sources(rows * 2, rng, pool)
        ask_greater = ((page_num + variant_index) % 2 == 0)
        page.extra = {"ask_greater": ask_greater}
        for i in range(rows):
            a, b = rng.sample(range(low, max(high, low + 4) + 1), 2)
            ans = max(a, b) if ask_greater else min(a, b)
            page.items.append({
                "idx": i + 1,
                "left_src": srcs[2 * i],
                "right_src": srcs[2 * i + 1],
                "left_n": a,
                "right_n": b,
                "answer": str(ans),
            })

    elif topic == "addition":
        g = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])
        d = DIFFICULTY_PROFILES.get(cfg.difficulty, DIFFICULTY_PROFILES["Medium"])
        max_sum = min(25, max(4, int(round(g["max_add"] * d["scale"]))))
        rows = _row_count_for_grade_and_diff(cfg, default_even=4, default_odd=5, variant_index=page_num + variant_index + 1)
        srcs = pick_unique_sources(rows * 2, rng, pool)
        for i in range(rows):
            a = rng.randint(1, max(2, max_sum // 2))
            b = rng.randint(1, max(2, max_sum - a))
            page.items.append({
                "idx": i + 1,
                "left_src": srcs[2 * i],
                "right_src": srcs[2 * i + 1],
                "left_n": a,
                "right_n": b,
                "answer": str(a + b),
            })

    elif topic == "subtraction":
        rows = _row_count_for_grade_and_diff(cfg, default_even=4, default_odd=5, variant_index=page_num + variant_index + 1)
        srcs = pick_unique_sources(rows * 2, rng, pool)
        for i in range(rows):
            total = rng.randint(max(3, low + 1), max(4, high))
            take = rng.randint(1, max(1, total - 1))
            page.items.append({
                "idx": i + 1,
                "left_src": srcs[2 * i],
                "right_src": srcs[2 * i + 1],
                "left_n": total,
                "right_n": take,
                "answer": str(total - take),
            })

    elif topic in ("pattern", "science_pattern", "sel_pattern"):
        rows = _row_count_for_grade_and_diff(cfg, default_even=4, default_odd=5, variant_index=page_num + variant_index + 1)
        srcs = pick_unique_sources(rows * 3, rng, pool)
        labels = ["A", "B", "C"]
        for i in range(rows):
            a, b, c_dist = srcs[3 * i], srcs[3 * i + 1], srcs[3 * i + 2]
            if cfg.difficulty == "Easy":
                pattern_type = 0
            elif cfg.difficulty == "Challenge":
                pattern_type = (i + variant_index + 1) % 3
            else:
                pattern_type = (i + variant_index) % 3

            if pattern_type == 0:
                seq, correct = [a, b, a, b], a
            elif pattern_type == 1:
                seq, correct = [a, a, b, a], a
            else:
                seq, correct = [a, b, b, a], b

            choices = [a, b, c_dist]
            rng.shuffle(choices)
            correct_idx = choices.index(correct)
            correct_label = labels[correct_idx]
            page.items.append({
                "idx": i + 1,
                "seq": seq,
                "choices": choices,
                "correct_idx": correct_idx,
                "answer": f"{correct_label} ({correct[0]})",
            })

    else:
        srcs = pick_unique_sources(3, rng, pool)
        max_val = 5 if cfg.difficulty == "Easy" else (10 if cfg.difficulty == "Challenge" else 7)
        vals = rng.sample(range(1, max(4, max_val + 1)), 3)
        legend = [{"src": srcs[k], "val": vals[k]} for k in range(3)]
        page.extra = {"legend": legend}
        num_q = 4 if cfg.difficulty == "Easy" else 6
        for idx in range(num_q):
            l1 = legend[(idx + variant_index) % 3]
            l2 = legend[(idx + variant_index + 1) % 3]
            is_add = True if cfg.difficulty == "Easy" else ((idx + variant_index) % 2 == 0)
            if not is_add and l1["val"] < l2["val"]:
                l1, l2 = l2, l1
            ans = (l1["val"] + l2["val"]) if is_add else (l1["val"] - l2["val"])
            page.items.append({
                "idx": idx + 1,
                "left_src": l1["src"],
                "right_src": l2["src"],
                "op": "+" if is_add else "-",
                "answer": str(ans),
            })

    return page



def generate_single_page_data(
    page_num: int,
    topic: str,
    cfg: WorksheetConfig,
    pool: list[Path],
    rng: random.Random,
    variant_index: int = 0,
) -> PageData:
    base_title, base_inst = TOPICS[topic]
    accent, tint = PALETTES[(page_num - 1 + variant_index + rng.randint(0, 3)) % len(PALETTES)]
    badge = pick_unique_sources(1, rng, pool)[0]
    low, high = _number_range(cfg)
    layout_id = page_num * 3 + variant_index + rng.randint(0, 5)

    title_variants = [
        base_title,
        f"{base_title} - Set {variant_index + 1}",
        f"{base_title} (Practice {page_num})",
        f"{base_title} - Challenge",
    ]
    chosen_title = title_variants[variant_index % len(title_variants)] if variant_index > 0 else base_title

    page = PageData(
        page_num=page_num,
        topic=topic,
        title=chosen_title,
        instruction=base_inst,
        layout_id=layout_id,
        accent_hex=accent,
        tint_hex=tint,
        badge_src=badge,
    )

    if topic in ("counting", "science_habitat", "sel_feelings"):
        grid_shapes = [(3, 3), (2, 4), (2, 3), (3, 2)]
        rows, cols = grid_shapes[(page_num + variant_index) % len(grid_shapes)]
        n = rows * cols
        srcs = pick_unique_sources(n, rng, pool)
        page.extra = {"rows": rows, "cols": cols}
        used_counts: list[int] = []
        for i in range(n):
            cnt = rng.randint(low, high)
            if cnt in used_counts and (high - low + 1) >= n:
                candidates = [k for k in range(low, high + 1) if k not in used_counts]
                if candidates:
                    cnt = rng.choice(candidates)
            used_counts.append(cnt)
            page.items.append({"idx": i + 1, "src": srcs[i], "count": cnt, "answer": str(cnt)})

    elif topic in ("comparing", "science_compare", "sel_compare"):
        rows = 4 if (page_num + variant_index) % 2 == 0 else 5
        srcs = pick_unique_sources(rows * 2, rng, pool)
        for i in range(rows):
            ln = rng.randint(low, high)
            rn = rng.randint(low, high)
            if i == 0 and ln == rn:
                rn = min(25, ln + 1)
            sym = ">" if ln > rn else ("<" if ln < rn else "=")
            page.items.append({
                "idx": i + 1,
                "left_src": srcs[2 * i],
                "right_src": srcs[2 * i + 1],
                "left_n": ln,
                "right_n": rn,
                "answer": sym,
            })

    elif topic in ("matching", "science_match"):
        rows = 4 if (page_num + variant_index) % 2 == 1 else 5
        srcs = pick_unique_sources(rows, rng, pool)
        pool_nums = list(range(low, max(high, low + rows + 2) + 1))
        true_nums = rng.sample(pool_nums, min(rows, len(pool_nums)))
        right_nums = list(true_nums)
        rng.shuffle(right_nums)
        page.extra = {"right_nums": right_nums}
        for i in range(rows):
            page.items.append({
                "idx": i + 1,
                "src": srcs[i],
                "count": true_nums[i],
                "answer": str(true_nums[i]),
            })

    elif topic == "greater_less":
        rows = 4 if (page_num + variant_index) % 2 == 0 else 5
        srcs = pick_unique_sources(rows * 2, rng, pool)
        ask_greater = ((page_num + variant_index) % 2 == 0)
        page.extra = {"ask_greater": ask_greater}
        for i in range(rows):
            a, b = rng.sample(range(low, max(high, low + 4) + 1), 2)
            ans = max(a, b) if ask_greater else min(a, b)
            page.items.append({
                "idx": i + 1,
                "left_src": srcs[2 * i],
                "right_src": srcs[2 * i + 1],
                "left_n": a,
                "right_n": b,
                "answer": str(ans),
            })

    elif topic == "addition":
        g = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])
        max_sum = min(25, g["max_add"])
        rows = 4 if (page_num + variant_index) % 2 == 1 else 5
        srcs = pick_unique_sources(rows * 2, rng, pool)
        for i in range(rows):
            a = rng.randint(1, max(2, max_sum // 2))
            b = rng.randint(1, max(2, max_sum - a))
            page.items.append({
                "idx": i + 1,
                "left_src": srcs[2 * i],
                "right_src": srcs[2 * i + 1],
                "left_n": a,
                "right_n": b,
                "answer": str(a + b),
            })

    elif topic == "subtraction":
        rows = 4 if (page_num + variant_index) % 2 == 1 else 5
        srcs = pick_unique_sources(rows * 2, rng, pool)
        for i in range(rows):
            total = rng.randint(3, max(4, high))
            take = rng.randint(1, total - 1)
            page.items.append({
                "idx": i + 1,
                "left_src": srcs[2 * i],
                "right_src": srcs[2 * i + 1],
                "left_n": total,
                "right_n": take,
                "answer": str(total - take),
            })

    elif topic in ("pattern", "science_pattern", "sel_pattern"):
        rows = 4 if (page_num + variant_index) % 2 == 1 else 5
        srcs = pick_unique_sources(rows * 3, rng, pool)
        labels = ["A", "B", "C"]
        for i in range(rows):
            a, b, c_dist = srcs[3 * i], srcs[3 * i + 1], srcs[3 * i + 2]
            pattern_type = (i + variant_index) % 3
            if pattern_type == 0:
                seq, correct = [a, b, a, b], a
            elif pattern_type == 1:
                seq, correct = [a, a, b, a], a
            else:
                seq, correct = [a, b, b, a], b

            choices = [a, b, c_dist]
            rng.shuffle(choices)
            correct_idx = choices.index(correct)
            correct_label = labels[correct_idx]
            page.items.append({
                "idx": i + 1,
                "seq": seq,
                "choices": choices,
                "correct_idx": correct_idx,
                "answer": f"{correct_label} ({correct[0]})",
            })

    else:
        srcs = pick_unique_sources(3, rng, pool)
        vals = rng.sample(range(1, 8), 3)
        legend = [{"src": srcs[k], "val": vals[k]} for k in range(3)]
        page.extra = {"legend": legend}
        for idx in range(6):
            l1 = legend[(idx + variant_index) % 3]
            l2 = legend[(idx + variant_index + 1) % 3]
            is_add = ((idx + variant_index) % 2 == 0)
            if not is_add and l1["val"] < l2["val"]:
                l1, l2 = l2, l1
            ans = (l1["val"] + l2["val"]) if is_add else (l1["val"] - l2["val"])
            page.items.append({
                "idx": idx + 1,
                "left_src": l1["src"],
                "right_src": l2["src"],
                "op": "+" if is_add else "-",
                "answer": str(ans),
            })

    return page


def generate_packet_data(cfg: WorksheetConfig, categories_map: dict[str, list[Path]]) -> list[PageData]:
    rng = random.Random(cfg.seed)
    pool = get_pool_for_categories(categories_map, cfg.selected_categories)
    active_topics = [t for t in cfg.selected_topics if t in TOPICS] or list(TOPICS.keys())
    total_pages = max(4, min(40, int(cfg.total_pages)))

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
            t_next = active_topics[len(topic_seq) % len(active_topics)]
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

    if updated.topic in ("counting", "science_habitat", "sel_feelings", "matching", "science_match"):
        srcs = pick_unique_sources(len(updated.items), rng, pool)
        for idx, it in enumerate(updated.items):
            it["src"] = srcs[idx]

    elif updated.topic in ("comparing", "science_compare", "sel_compare", "greater_less", "addition", "subtraction"):
        srcs = pick_unique_sources(len(updated.items) * 2, rng, pool)
        for idx, it in enumerate(updated.items):
            it["left_src"] = srcs[2 * idx]
            it["right_src"] = srcs[2 * idx + 1]

    elif updated.topic in ("pattern", "science_pattern", "sel_pattern"):
        srcs = pick_unique_sources(len(updated.items) * 3, rng, pool)
        labels = ["A", "B", "C"]
        for idx, it in enumerate(updated.items):
            a, b, c_dist = srcs[3 * idx], srcs[3 * idx + 1], srcs[3 * idx + 2]
            ptype = idx % 3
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
            it["answer"] = f"{labels[c_idx]} ({correct[0]})"

    elif updated.topic in ("picture_value", "sel_value"):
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
        new_p = generate_single_page_data(page_num, target_page.topic, cfg, pool, rng, variant_index=page_num)
        updated[page_num - 1] = new_p
        return updated, f"สุ่มโจทย์และรูปภาพหน้า {page_num} ใหม่ทั้งหน้าแล้ว"

    if item_num < 1 or item_num > len(target_page.items):
        return updated, f"หน้า {page_num} มีทั้งหมด {len(target_page.items)} ข้อ กรุณาระบุข้อ 1-{len(target_page.items)}"

    item = target_page.items[item_num - 1]
    topic = target_page.topic

    if action_type == "สุ่มรูปภาพข้อนี้ใหม่ (Change Picture)":
        new_srcs = pick_unique_sources(3, rng, pool)
        if "src" in item:
            item["src"] = new_srcs[0]
        if "left_src" in item:
            item["left_src"] = new_srcs[0]
        if "right_src" in item:
            item["right_src"] = new_srcs[1]
        if topic in ("pattern", "science_pattern", "sel_pattern"):
            a, b, c_dist = new_srcs[0], new_srcs[1], new_srcs[2]
            item["seq"] = [a, b, a, b]
            choices = [a, b, c_dist]
            rng.shuffle(choices)
            c_idx = choices.index(a)
            item["choices"] = choices
            item["correct_idx"] = c_idx
            item["answer"] = f"{['A', 'B', 'C'][c_idx]} ({a[0]})"
        return updated, f"เปลี่ยนรูปภาพหน้า {page_num} ข้อ {item_num} แล้ว"

    a_val = max(1, min(25, int(num_a or 1)))
    b_val = max(1, min(25, int(num_b or 1)))

    if topic in ("counting", "science_habitat", "sel_feelings", "matching", "science_match"):
        item["count"] = a_val
        item["answer"] = str(a_val)
        if topic in ("matching", "science_match"):
            target_page.extra["right_nums"] = [it["count"] for it in target_page.items]
            rng.shuffle(target_page.extra["right_nums"])
        return updated, f"แก้จำนวนหน้า {page_num} ข้อ {item_num} เป็น {a_val} แล้ว"

    if topic in ("comparing", "science_compare", "sel_compare"):
        item["left_n"] = a_val
        item["right_n"] = b_val
        item["answer"] = ">" if a_val > b_val else ("<" if a_val < b_val else "=")
        return updated, f"แก้ข้อเปรียบเทียบหน้า {page_num} ข้อ {item_num} เป็น {a_val} กับ {b_val} ({item['answer']}) แล้ว"

    if topic == "greater_less":
        if a_val == b_val:
            b_val = a_val + 1 if a_val < 25 else a_val - 1
        item["left_n"] = a_val
        item["right_n"] = b_val
        ask_g = target_page.extra.get("ask_greater", True)
        item["answer"] = str(max(a_val, b_val) if ask_g else min(a_val, b_val))
        return updated, f"แก้หน้า {page_num} ข้อ {item_num} เป็น {a_val} กับ {b_val} (คำตอบ {item['answer']}) แล้ว"

    if topic == "addition":
        item["left_n"] = a_val
        item["right_n"] = b_val
        item["answer"] = str(a_val + b_val)
        return updated, f"แก้โจทย์บวกหน้า {page_num} ข้อ {item_num} เป็น {a_val} + {b_val} = {a_val + b_val} แล้ว"

    if topic == "subtraction":
        if a_val <= b_val:
            a_val = b_val + 1
        item["left_n"] = a_val
        item["right_n"] = b_val
        item["answer"] = str(a_val - b_val)
        return updated, f"แก้โจทย์ลบหน้า {page_num} ข้อ {item_num} เป็น {a_val} - {b_val} = {a_val - b_val} แล้ว"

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
        # Strict bounding fit with 8% inner breathing room so art never touches or overflows box edges
        pad_x = max(1.5, w * 0.06)
        pad_y = max(1.5, h * 0.06)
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
    """Compute exact rows and cols that fit all `count` items inside (w, h) cleanly."""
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
    # Up to 25 items: 5 columns x 5 rows
    return (5, 5)


def draw_animal_cluster(
    c: canvas.Canvas,
    src: tuple[str, str | None],
    x: float,
    y: float,
    w: float,
    h: float,
    count: int,
):
    """Draw `count` items strictly inside box [x, y, x+w, y+h] with zero overflow."""
    if count <= 0 or w <= 4 or h <= 4:
        return

    c.saveState()
    # Hard clip to the assigned bounding rectangle so no art can ever escape
    clip_path = c.beginPath()
    clip_path.rect(x, y, w, h)
    c.clipPath(clip_path, stroke=0)

    rows, cols = _cluster_grid_dims(count, w, h)
    # Ensure enough rows exist for `count` items at `cols` per row
    rows = max(rows, math.ceil(count / cols))

    gap_x = min(5.0, max(1.5, w * 0.025))
    gap_y = min(5.0, max(1.5, h * 0.03))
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
):
    c.saveState()
    c.setStrokeColor(accent if overlay_answer is None else colors.HexColor("#DC2626"))
    c.setFillColor(colors.white if overlay_answer is None else colors.HexColor("#FEF2F2"))
    c.setLineWidth(1.4 if overlay_answer is None else 2.0)
    if overlay_answer is None:
        c.setDash([4, 2.5])
    c.roundRect(bx, by, bw, bh, radius=5, stroke=1, fill=1)
    c.setDash([])

    if hint and overlay_answer is None:
        c.setFillColor(colors.HexColor("#64748B"))
        c.setFont("Helvetica", 6.5)
        c.drawCentredString(bx + bw / 2.0, by + bh + 1.5, hint)

    if overlay_answer is not None:
        c.setFillColor(colors.HexColor("#DC2626"))
        font_sz = 12.5 if len(overlay_answer) <= 2 else 9.5
        c.setFont("Helvetica-Bold", font_sz)
        c.drawCentredString(bx + bw / 2.0, by + bh / 2.0 - font_sz * 0.35, overlay_answer)
    c.restoreState()


def _resolve_frame_mode(page: PageData, frame_style: str) -> int:
    fixed = FRAME_OPTIONS.get(frame_style, -1)
    if fixed >= 0:
        return fixed
    return page.layout_id % 4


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
    margin_x = 0.38 * inch
    margin_top = 0.32 * inch
    margin_bottom = 0.42 * inch
    content_w = page_w - 2 * margin_x

    c.saveState()
    mode = _resolve_frame_mode(page, cfg.frame_style)
    c.setStrokeColor(accent)
    frame_bottom = 22.0
    frame_h = page_h - 34.0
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

    header_h = 54.0
    hy = page_h - margin_top
    c.saveState()
    c.setStrokeColor(accent)
    c.setFillColor(tint)
    c.setLineWidth(1.2)
    c.roundRect(margin_x, hy - header_h, content_w, header_h, radius=8, stroke=1, fill=1)

    if is_answer_overlay:
        display_title = f"[ANSWER KEY — Page {page.page_num}] {page.title}"
        title_font_sz = 13.5 if len(display_title) > 54 else 15.0
    else:
        display_title = page.title
        title_font_sz = 16.0 if len(display_title) > 42 else 18.0

    c.setFillColor(accent)
    c.setFont(font_name, title_font_sz)
    c.drawCentredString(margin_x + content_w / 2.0, hy - 22, display_title)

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
    draw_animal_image(c, page.badge_src, margin_x + 6, iy - inst_h + 2, inst_h - 4, inst_h - 4)
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 9.0)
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
    c.drawCentredString(page_w / 2.0, 10.0, footer_str)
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
    t = page.topic

    if t in ("counting", "science_habitat", "sel_feelings"):
        rows = page.extra.get("rows", 3)
        cols = page.extra.get("cols", 3)
        gap = 6.5
        cw = (w - gap * (cols - 1)) / cols
        ch = (h - gap * (rows - 1)) / rows
        for idx, item in enumerate(page.items):
            r, col = divmod(idx, cols)
            cx = x + col * (cw + gap)
            cy = top_y - (r + 1) * ch - r * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.2)
            c.roundRect(cx, cy, cw, ch, radius=8, stroke=1, fill=1)

            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 9.5)
            c.drawString(cx + 7, cy + ch - 13, f"{item['idx']}.")

            bw = min(52.0, cw * 0.42)
            bh = min(24.0, ch * 0.17)
            bx = cx + (cw - bw) / 2.0
            by = cy + 5.0
            draw_answer_box(
                c,
                bx,
                by,
                bw,
                bh,
                accent,
                "Answer",
                overlay_answer=item["answer"] if is_answer_overlay else None,
            )

            img_top = cy + ch - 15.0
            img_bot = by + bh + 10.0
            img_h = max(16.0, img_top - img_bot)
            draw_animal_cluster(c, item["src"], cx + 6, img_bot, cw - 12, img_h, item["count"])
            c.restoreState()

    elif t in ("comparing", "science_compare", "sel_compare"):
        rows = len(page.items)
        gap = 6.5
        rh = (h - gap * (rows - 1)) / rows
        for idx, item in enumerate(page.items):
            ry = top_y - (idx + 1) * rh - idx * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.2)
            c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)

            box_sz = min(34.0, rh * 0.36)
            mid_x = x + w / 2.0 - box_sz / 2.0
            mid_y = ry + (rh - box_sz) / 2.0 - 2.0
            draw_answer_box(
                c,
                mid_x,
                mid_y,
                box_sz,
                box_sz,
                accent,
                "> / < / =",
                overlay_answer=item["answer"] if is_answer_overlay else None,
            )

            left_x = x + 6
            left_w = max(24.0, (mid_x - 6) - left_x)
            right_x = mid_x + box_sz + 6
            right_w = max(24.0, (x + w - 6) - right_x)
            inner_y = ry + 5
            inner_h = max(16.0, rh - 10)
            draw_animal_cluster(c, item["left_src"], left_x, inner_y, left_w, inner_h, item["left_n"])
            draw_animal_cluster(c, item["right_src"], right_x, inner_y, right_w, inner_h, item["right_n"])
            c.restoreState()

    elif t in ("matching", "science_match"):
        rows = len(page.items)
        right_nums = page.extra.get("right_nums", [it["count"] for it in page.items])
        gap = 6.5
        rh = (h - gap * (rows - 1)) / rows
        left_w = w * 0.62
        right_w = w * 0.18
        num_box_h = min(48.0, rh * 0.55)
        for idx, item in enumerate(page.items):
            ry = top_y - (idx + 1) * rh - idx * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.1)
            c.roundRect(x, ry, left_w, rh, radius=7, stroke=1, fill=1)
            draw_animal_cluster(c, item["src"], x + 6, ry + 5, left_w - 12, max(16.0, rh - 10), item["count"])

            rx = x + w - right_w
            ny = ry + (rh - num_box_h) / 2.0
            c.setFillColor(tint)
            c.roundRect(rx, ny, right_w, num_box_h, radius=8, stroke=1, fill=1)
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 18)
            c.drawCentredString(rx + right_w / 2.0, ny + num_box_h / 2.0 - 6, str(right_nums[idx]))

            left_dot_x = x + left_w + 14
            left_dot_y = ry + rh / 2.0
            c.setFillColor(accent)
            c.circle(left_dot_x, left_dot_y, 3.8, stroke=1, fill=1)

            if is_answer_overlay:
                match_row = right_nums.index(item["count"]) if item["count"] in right_nums else idx
                m_ry = top_y - (match_row + 1) * rh - match_row * gap
                right_dot_x = rx - 14
                right_dot_y = m_ry + rh / 2.0
                c.setStrokeColor(colors.HexColor("#DC2626"))
                c.setLineWidth(2.2)
                c.line(left_dot_x, left_dot_y, right_dot_x, right_dot_y)
                c.setFillColor(colors.HexColor("#DC2626"))
                c.circle(right_dot_x, right_dot_y, 4.2, stroke=1, fill=1)
            else:
                c.circle(rx - 14, ry + rh / 2.0, 3.8, stroke=1, fill=1)
            c.restoreState()

    elif t == "greater_less":
        rows = len(page.items)
        gap = 6.5
        rh = (h - gap * (rows - 1)) / rows
        ask_g = page.extra.get("ask_greater", True)
        for idx, item in enumerate(page.items):
            ry = top_y - (idx + 1) * rh - idx * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.2)
            c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)

            ans_bw = 54.0
            ans_bh = min(26.0, rh * 0.25)
            ans_bx = x + w - ans_bw - 8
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

            prompt_h = 13.0
            img_bot = ry + prompt_h + 3.0
            img_top = ry + rh - 4.0
            img_h = max(14.0, img_top - img_bot)
            groups_w = max(40.0, (ans_bx - 10) - (x + 8))
            half_w = (groups_w - 10) / 2.0

            draw_animal_cluster(c, item["left_src"], x + 8, img_bot, half_w, img_h, item["left_n"])
            draw_animal_cluster(c, item["right_src"], x + 8 + half_w + 10, img_bot, half_w, img_h, item["right_n"])

            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 8.0)
            prompt_txt = (
                f"Write GREATER number ({item['left_n']} or {item['right_n']}):"
                if ask_g
                else f"Write LESS number ({item['left_n']} or {item['right_n']}):"
            )
            c.drawString(x + 8, ry + 4, prompt_txt)
            c.restoreState()

    elif t in ("addition", "subtraction"):
        rows = len(page.items)
        gap = 6.5
        rh = (h - gap * (rows - 1)) / rows
        op_sym = "+" if t == "addition" else "-"
        box_hint = "Sum" if t == "addition" else "Left"
        for idx, item in enumerate(page.items):
            ry = top_y - (idx + 1) * rh - idx * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.2)
            c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)

            bw = 50.0
            bh = min(28.0, rh * 0.28)
            ans_x = x + w - bw - 8
            ans_y = ry + (rh - bh) / 2.0
            draw_answer_box(
                c,
                ans_x,
                ans_y,
                bw,
                bh,
                accent,
                box_hint,
                overlay_answer=item["answer"] if is_answer_overlay else None,
            )

            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 16)
            c.drawCentredString(ans_x - 12, ry + rh / 2.0 - 5, "=")

            usable_w = max(40.0, (ans_x - 22) - (x + 8))
            part_w = max(16.0, (usable_w - 18) / 2.0)
            inner_y = ry + 5
            inner_h = max(16.0, rh - 10)
            draw_animal_cluster(c, item["left_src"], x + 8, inner_y, part_w, inner_h, item["left_n"])
            c.drawCentredString(x + 8 + part_w + 9, ry + rh / 2.0 - 5, op_sym)
            draw_animal_cluster(c, item["right_src"], x + 8 + part_w + 18, inner_y, part_w, inner_h, item["right_n"])
            c.restoreState()

    elif t in ("pattern", "science_pattern", "sel_pattern"):
        rows = len(page.items)
        gap = 6.5
        rh = (h - gap * (rows - 1)) / rows
        for idx, item in enumerate(page.items):
            ry = top_y - (idx + 1) * rh - idx * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.2)
            c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)

            choice_panel_w = w * 0.35
            panel_x = x + w - choice_panel_w - 8
            c.setStrokeColor(accent)
            c.setFillColor(tint)
            c.setLineWidth(1.0)
            c.roundRect(panel_x, ry + 5, choice_panel_w, rh - 10, radius=6, stroke=1, fill=1)
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 7.5)
            c.drawCentredString(panel_x + choice_panel_w / 2.0, ry + rh - 13, "Circle the next picture:")

            seq = item["seq"]
            seq_w = max(24.0, (panel_x - 14) - (x + 8))
            slot_w = max(12.0, (seq_w - 6 * (len(seq) - 1)) / len(seq))
            for s_idx, src in enumerate(seq):
                sx = x + 8 + s_idx * (slot_w + 6)
                draw_animal_image(c, src, sx, ry + 8, slot_w, max(16.0, rh - 16))

            choices = item["choices"]
            labels = ["A", "B", "C"]
            correct_idx = item.get("correct_idx", 0)
            ch_w = max(12.0, (choice_panel_w - 22) / 3.0)
            ch_h = max(18.0, rh - 24)
            for c_idx, c_src in enumerate(choices):
                cx = panel_x + 5 + c_idx * (ch_w + 6)
                cy = ry + 7
                is_right = is_answer_overlay and (c_idx == correct_idx)
                c.setStrokeColor(colors.HexColor("#DC2626") if is_right else accent)
                c.setFillColor(colors.HexColor("#FEF2F2") if is_right else colors.white)
                c.setLineWidth(2.2 if is_right else 1.0)
                c.roundRect(cx, cy, ch_w, ch_h, radius=5, stroke=1, fill=1)
                c.setFillColor(colors.HexColor("#DC2626") if is_right else accent)
                c.setFont("Helvetica-Bold", 7.5)
                c.drawString(cx + 3, cy + ch_h - 9, labels[c_idx])
                draw_animal_image(c, c_src, cx + 3, cy + 3, max(8.0, ch_w - 6), max(10.0, ch_h - 12))
            c.restoreState()

    else:
        legend = page.extra.get("legend", [])
        legend_h = 74.0
        legend_y = top_y - legend_h
        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(tint)
        c.setLineWidth(1.2)
        c.roundRect(x, legend_y, w, legend_h, radius=8, stroke=1, fill=1)
        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 9.0)
        c.drawString(x + 10, legend_y + legend_h - 13, "Picture Value Key:")
        col_w = w / 3.0
        for idx, l_item in enumerate(legend):
            lx = x + idx * col_w + 10
            draw_animal_image(c, l_item["src"], lx, legend_y + 7, 38, 42)
            c.setFillColor(colors.HexColor("#0F172A"))
            c.setFont("Helvetica-Bold", 12.5)
            c.drawString(lx + 44, legend_y + 22, f"= {l_item['val']}")
        c.restoreState()

        grid_top = legend_y - 8.0
        grid_h = max(80.0, grid_top - (top_y - h))
        rows, cols = 3, 2
        gap = 7.0
        cw = (w - gap * (cols - 1)) / cols
        ch = (grid_h - gap * (rows - 1)) / rows
        for idx, item in enumerate(page.items):
            r, col = divmod(idx, cols)
            cx = x + col * (cw + gap)
            cy = grid_top - (r + 1) * ch - r * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white)
            c.setLineWidth(1.2)
            c.roundRect(cx, cy, cw, ch, radius=8, stroke=1, fill=1)
            bw, bh = 48.0, 28.0
            bx, by = cx + cw - bw - 8, cy + (ch - bh) / 2.0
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
            eq_w = max(30.0, (bx - 10) - (cx + 8))
            item_w = max(14.0, (eq_w - 30) / 2.0)
            draw_animal_image(c, item["left_src"], cx + 8, cy + 10, item_w, max(16.0, ch - 20))
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 14)
            c.drawCentredString(cx + 8 + item_w + 8, cy + ch / 2.0 - 5, item["op"])
            draw_animal_image(c, item["right_src"], cx + 8 + item_w + 16, cy + 10, item_w, max(16.0, ch - 20))
            c.drawCentredString(bx - 8, cy + ch / 2.0 - 5, "=")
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
    c.setTitle(f"Worksheets - {cfg.grade_level}")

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
    for dx in range(-width, width + 1):
        for dy in range(-width, width + 1):
            if dx != 0 or dy != 0:
                draw.text((x + dx, y + dy), text, font=font, fill=outline)
    draw.text((x, y), text, font=font, fill=fill)


def render_square_cover_png(
    cfg: WorksheetConfig,
    pages: list[PageData],
    worksheet_png_pages: list[bytes],
    categories_map: dict[str, list[Path]],
    size_px: int = 1200,
) -> bytes:
    """Cover inspired by the user's reference cover layout (large bold title, No Prep badge,
    tilted worksheet & answer key previews, page count badge, and Happy Paws Learning footer)."""
    bg_top = (152, 219, 134)
    bg_bot = (118, 198, 106)
    ink_dark = (22, 36, 48)
    teal_title = (11, 136, 130)
    crimson_badge = (214, 38, 62)
    amber_badge = (250, 196, 25)
    white = (255, 255, 255)

    cover = Image.new("RGB", (size_px, size_px), bg_top)
    draw = ImageDraw.Draw(cover)

    # Subtle vertical gradient & diagonal sun rays
    for y in range(size_px):
        t = y / max(1, size_px - 1)
        col = tuple(int(bg_top[i] * (1 - t) + bg_bot[i] * t) for i in range(3))
        draw.line([(0, y), (size_px, y)], fill=col)

    cx0, cy0 = size_px // 2, 430
    for ray_i in range(12):
        ang = math.radians(ray_i * 30 + 12)
        x_end = int(cx0 + math.cos(ang) * 1100)
        y_end = int(cy0 + math.sin(ang) * 1100)
        x_end2 = int(cx0 + math.cos(ang + 0.14) * 1100)
        y_end2 = int(cy0 + math.sin(ang + 0.14) * 1100)
        draw.polygon([(cx0, cy0), (x_end, y_end), (x_end2, y_end2)], fill=(172, 232, 152))

    font_main_title = _load_pil_font(74, bold=True)
    font_sub_title = _load_pil_font(62, bold=True)
    font_noprep = _load_pil_font(34, bold=True)
    font_pages_num = _load_pil_font(44, bold=True)
    font_pages_lbl = _load_pil_font(28, bold=True)
    font_brand = _load_pil_font(46, bold=True)

    grade_short = GRADE_LEVELS.get(cfg.grade_level, {}).get("grade_tag", cfg.grade_level)
    subj_label = cfg.subject if cfg.subject != "All Subjects (Mix & Match)" else "Multi-Subject"
    hero_line1 = f"{grade_short} {subj_label}"
    if len(hero_line1) > 24:
        hero_line1 = f"{grade_short} Worksheets"

    unique_titles = []
    for p in pages:
        clean_t = p.title.split(" - ")[0].split(" (Practice")[0]
        if clean_t not in unique_titles:
            unique_titles.append(clean_t)
    hero_line2 = unique_titles[0] if len(unique_titles) == 1 else "Varied Skill Grids"

    _draw_outlined_text(draw, (64, 34), hero_line1, font_main_title, teal_title, white, width=5)
    _draw_outlined_text(draw, (64, 122), hero_line2, font_sub_title, teal_title, white, width=5)

    # Prominent "No Prep Printable" badge on the left
    badge_box = [42, 222, 365, 342]
    draw.rounded_rectangle(badge_box, radius=24, fill=amber_badge, outline=white, width=5)
    draw.text((66, 240), "NO PREP", fill=crimson_badge, font=font_noprep)
    draw.text((66, 284), "PRINTABLE", fill=ink_dark, font=font_noprep)

    # Tilted worksheet & answer key preview cards
    card_specs = [
        (0, -6.0, 295, 225),
        (1, 5.5, 675, 230),
    ]
    if len(worksheet_png_pages) > len(pages):
        card_specs.append((len(pages), -4.0, 485, 360))

    for p_idx, angle_deg, px_center, py_center in card_specs:
        if p_idx < len(worksheet_png_pages):
            pg_img = Image.open(io.BytesIO(worksheet_png_pages[p_idx])).convert("RGBA")
            pg_img.thumbnail((430, 540))
            # Add crisp white border frame around preview card
            framed = Image.new("RGBA", (pg_img.width + 18, pg_img.height + 18), (255, 255, 255, 255))
            framed.paste(pg_img, (9, 9), pg_img)
            rot = framed.rotate(angle_deg, expand=True, resample=Image.Resampling.BICUBIC)
            rx = int(px_center - rot.width // 2)
            ry = int(py_center - rot.height // 2)
            cover.paste(rot, (rx, ry), rot)

    # Page count badge in bottom center
    pg_badge = [510, 885, 690, 1025]
    draw.rounded_rectangle(pg_badge, radius=20, fill=crimson_badge, outline=white, width=4)
    pg_str = str(len(pages))
    draw.text((555, 902), pg_str, fill=white, font=font_pages_num)
    draw.text((545, 962), "PAGES", fill=(254, 240, 138), font=font_pages_lbl)

    # Storefront brand name at bottom left
    _draw_outlined_text(draw, (48, 1110), "Happy Paws Learning", font_brand, teal_title, white, width=4)

    # Cute animal mascot on bottom right
    pool = get_pool_for_categories(categories_map, cfg.selected_categories)
    if pool:
        try:
            st_img = Image.open(pool[-1]).convert("RGBA")
            st_img.thumbnail((190, 190))
            cover.paste(
                st_img,
                (size_px - st_img.width - 42, size_px - st_img.height - 24),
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
        clean_t = p.title.split(" - ")[0].split(" (Practice")[0]
        if clean_t not in topic_names:
            topic_names.append(clean_t)
    topics_bullet = "\n".join(f"• {t}" for t in topic_names)
    title = (
        f"{grade_tag} No Prep Printable Worksheets | {len(pages)} Pages {cfg.difficulty} "
        f"(Varied Layouts + Answer Key)"
    )[:100]

    tags = ", ".join([
        "no prep printable",
        f"{grade_tag.lower()} worksheets",
        "printable worksheets",
        "math worksheets",
        "science worksheets",
        "sel worksheets",
        "morning work",
        "centers",
        "homeschool",
        "answer key included",
        cfg.difficulty.lower(),
    ])

    description = f"""Save time with these No Prep Printable {grade_tag} Worksheets ({len(pages)} pages, {cfg.difficulty} level) plus a full Answer Key overlaid directly on matching worksheet pages, formatted on standard 8.5" x 11" pages!

WHAT IS INCLUDED ({len(pages)} WORKSHEET PAGES + ANSWER KEY):
{topics_bullet}
• Matching Answer Key pages showing answers right on the worksheet layout

KEY FEATURES:
• No prep printable — just print and go on 8.5" x 11" US Letter paper
• Varied layouts and fresh problem sets across pages with overflow-safe image grids
• Selectable frames and fonts with real-time preview
• Ideal for morning work, centers, small groups, homework, and sub plans"""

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
        zf.writestr(f"no_prep_printable_worksheet_8.5x11_seed_{seed}.pdf", full_pdf)
        zf.writestr(f"tpt_4_page_preview_seed_{seed}.pdf", preview_pdf)
        zf.writestr("cover_1x1_square_no_prep_printable.png", cover_png)
        for p_num, png_b in preview_pngs:
            zf.writestr(f"tpt_preview_page_{p_num}.png", png_b)
        zf.writestr(
            "tpt_listing_details.txt",
            f"TITLE:\n{listing_kit['title']}\n\nTAGS:\n{listing_kit['tags']}\n\nDESCRIPTION:\n{listing_kit['description']}\n",
        )
    return zbuf.getvalue()
