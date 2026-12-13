import copy
import io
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
    high = max(low + 3, int(g["max_n"] * d["scale"]))
    return low, min(25, high)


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
        max_sum = g["max_add"]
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
    c.setLineWidth(1.3)
    cx, cy = x + w / 2.0, y + h / 2.0
    r = min(w, h) * 0.34
    c.circle(cx, cy, r * 0.82, stroke=1, fill=1)
    c.circle(cx - r * 0.62, cy + r * 0.62, r * 0.25, stroke=1, fill=1)
    c.circle(cx + r * 0.62, cy + r * 0.62, r * 0.25, stroke=1, fill=1)
    c.restoreState()


def draw_animal_image(c: canvas.Canvas, src: tuple[str, str | None], x: float, y: float, w: float, h: float):
    if w <= 4 or h <= 4:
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
        scale = min(w / iw, h / ih)
        dw, dh = iw * scale, ih * scale
        c.drawImage(
            reader,
            x + (w - dw) / 2.0,
            y + (h - dh) / 2.0,
            width=dw,
            height=dh,
            mask="auto",
            preserveAspectRatio=True,
        )
    except Exception:
        draw_fallback_animal(c, x, y, w, h)


def draw_animal_cluster(
    c: canvas.Canvas,
    src: tuple[str, str | None],
    x: float,
    y: float,
    w: float,
    h: float,
    count: int,
):
    if count <= 0 or w <= 6 or h <= 6:
        return
    if count == 1:
        rows, cols = (1, 1)
    elif count == 2:
        rows, cols = (1, 2)
    elif count in (3, 4):
        rows, cols = (2, 2)
    elif count in (5, 6):
        rows, cols = (2, 3)
    elif count <= 9:
        rows, cols = (3, 3)
    elif count <= 12:
        rows, cols = (3, 4)
    else:
        rows, cols = (4, 5)

    gap_x, gap_y = w * 0.04, h * 0.05
    slot_w = (w - gap_x * (cols - 1)) / cols
    slot_h = (h - gap_y * (rows - 1)) / rows

    for idx in range(count):
        r, col = divmod(idx, cols)
        items_in_row = min(cols, count - r * cols)
        row_w = items_in_row * slot_w + max(0, items_in_row - 1) * gap_x
        row_x = x + (w - row_w) / 2.0
        ix = row_x + col * (slot_w + gap_x)
        iy = y + h - (r + 1) * slot_h - r * gap_y
        draw_animal_image(c, src, ix, iy, slot_w, slot_h)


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
        c.setFont("Helvetica", 7)
        c.drawCentredString(bx + bw / 2.0, by + bh + 2, hint)

    if overlay_answer is not None:
        c.setFillColor(colors.HexColor("#DC2626"))
        font_sz = 13 if len(overlay_answer) <= 2 else 10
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
    margin_top = 0.34 * inch
    margin_bottom = 0.48 * inch
    content_w = page_w - 2 * margin_x

    c.saveState()
    mode = _resolve_frame_mode(page, cfg.frame_style)
    c.setStrokeColor(accent)
    frame_bottom = 24.0
    frame_h = page_h - 38.0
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
        c.rect(14, page_h - 20, page_w - 28, 6, stroke=1, fill=1)
        c.rect(14, frame_bottom, page_w - 28, 6, stroke=1, fill=1)
        c.setLineWidth(1.1)
        c.line(14, frame_bottom + 6, 14, page_h - 20)
        c.line(page_w - 14, frame_bottom + 6, page_w - 14, page_h - 20)
    c.restoreState()

    header_h = 58.0
    hy = page_h - margin_top
    c.saveState()
    c.setStrokeColor(accent)
    c.setFillColor(tint)
    c.setLineWidth(1.2)
    c.roundRect(margin_x, hy - header_h, content_w, header_h, radius=8, stroke=1, fill=1)

    if is_answer_overlay:
        display_title = f"[ANSWER KEY — Page {page.page_num}] {page.title}"
        title_font_sz = 14.5 if len(display_title) > 52 else 16.0
    else:
        display_title = page.title
        title_font_sz = 16.5 if len(display_title) > 42 else 18.5

    c.setFillColor(accent)
    c.setFont(font_name, title_font_sz)
    c.drawCentredString(margin_x + content_w / 2.0, hy - 24, display_title)

    c.setFillColor(colors.HexColor("#1E293B"))
    c.setFont("Helvetica-Bold" if is_answer_overlay else "Helvetica", 9.5)
    sub_line = (
        f"Answer Key for Worksheet Page {page.page_num} of {total_pages}  •  {cfg.grade_level}"
        if is_answer_overlay
        else "Name: _____________________________     Date: ___________________"
    )
    c.drawCentredString(margin_x + content_w / 2.0, hy - header_h + 10, sub_line)
    c.restoreState()

    inst_h = 26.0
    iy = hy - header_h - 6.0
    c.saveState()
    c.setStrokeColor(accent)
    c.setFillColor(colors.white)
    c.setLineWidth(1.0)
    c.roundRect(margin_x, iy - inst_h, content_w, inst_h, radius=6, stroke=1, fill=1)
    draw_animal_image(c, page.badge_src, margin_x + 6, iy - inst_h + 3, inst_h - 6, inst_h - 6)
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(margin_x + inst_h + 4, iy - inst_h / 2.0 - 3.5, page.instruction)
    c.restoreState()

    c.saveState()
    c.setFillColor(colors.HexColor("#DC2626") if is_answer_overlay else colors.HexColor("#475569"))
    c.setFont("Helvetica-Bold" if is_answer_overlay else "Helvetica", 8.5)
    footer_str = (
        f"ANSWER KEY — Page {page.page_num} of {total_pages}  •  {cfg.grade_level}  •  {cfg.difficulty}"
        if is_answer_overlay
        else f"Page {page.page_num} of {total_pages}  •  {cfg.grade_level}  •  {cfg.difficulty}"
    )
    c.drawCentredString(page_w / 2.0, 11.0, footer_str)
    c.restoreState()

    body_top = iy - inst_h - 8.0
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
        gap = 8.0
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
            c.setFont("Helvetica-Bold", 10)
            c.drawString(cx + 8, cy + ch - 14, f"{item['idx']}.")
            bw, bh = min(56.0, cw * 0.44), 28.0
            bx, by = cx + (cw - bw) / 2.0, cy + 7.0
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
            img_y = by + bh + 12.0
            img_h = max(24.0, (cy + ch - 18.0) - img_y)
            draw_animal_cluster(c, item["src"], cx + 10, img_y, cw - 20, img_h, item["count"])
            c.restoreState()

    elif t in ("comparing", "science_compare", "sel_compare"):
        rows = len(page.items)
        gap = 8.0
        rh = (h - gap * (rows - 1)) / rows
        for idx, item in enumerate(page.items):
            ry = top_y - (idx + 1) * rh - idx * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.2)
            c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)
            box_sz = min(40.0, rh * 0.48)
            mid_x = x + w / 2.0 - box_sz / 2.0
            mid_y = ry + (rh - box_sz) / 2.0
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
            left_w = (mid_x - 10) - (x + 10)
            right_x = mid_x + box_sz + 10
            right_w = (x + w - 10) - right_x
            draw_animal_cluster(c, item["left_src"], x + 10, ry + 8, left_w, rh - 16, item["left_n"])
            draw_animal_cluster(c, item["right_src"], right_x, ry + 8, right_w, rh - 16, item["right_n"])
            c.restoreState()

    elif t in ("matching", "science_match"):
        rows = len(page.items)
        right_nums = page.extra.get("right_nums", [it["count"] for it in page.items])
        gap = 8.0
        rh = (h - gap * (rows - 1)) / rows
        left_w = w * 0.56
        right_w = w * 0.22
        num_box_h = min(56.0, rh * 0.62)
        for idx, item in enumerate(page.items):
            ry = top_y - (idx + 1) * rh - idx * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.1)
            c.roundRect(x, ry, left_w, rh, radius=7, stroke=1, fill=1)
            draw_animal_cluster(c, item["src"], x + 8, ry + 6, left_w - 16, rh - 12, item["count"])

            rx = x + w - right_w
            ny = ry + (rh - num_box_h) / 2.0
            c.setFillColor(tint)
            c.roundRect(rx, ny, right_w, num_box_h, radius=8, stroke=1, fill=1)
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 20)
            c.drawCentredString(rx + right_w / 2.0, ny + num_box_h / 2.0 - 7, str(right_nums[idx]))

            left_dot_x = x + left_w + 16
            left_dot_y = ry + rh / 2.0
            c.setFillColor(accent)
            c.circle(left_dot_x, left_dot_y, 4.0, stroke=1, fill=1)

            if is_answer_overlay:
                match_row = right_nums.index(item["count"]) if item["count"] in right_nums else idx
                m_ry = top_y - (match_row + 1) * rh - match_row * gap
                right_dot_x = rx - 16
                right_dot_y = m_ry + rh / 2.0
                c.setStrokeColor(colors.HexColor("#DC2626"))
                c.setLineWidth(2.2)
                c.line(left_dot_x, left_dot_y, right_dot_x, right_dot_y)
                c.setFillColor(colors.HexColor("#DC2626"))
                c.circle(right_dot_x, right_dot_y, 4.5, stroke=1, fill=1)
            else:
                c.circle(rx - 16, ry + rh / 2.0, 4.0, stroke=1, fill=1)
            c.restoreState()

    elif t == "greater_less":
        rows = len(page.items)
        gap = 8.0
        rh = (h - gap * (rows - 1)) / rows
        ask_g = page.extra.get("ask_greater", True)
        for idx, item in enumerate(page.items):
            ry = top_y - (idx + 1) * rh - idx * gap
            c.saveState()
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.2)
            c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)
            half_w = (w - 92) / 2.0
            draw_animal_cluster(c, item["left_src"], x + 8, ry + 18, half_w - 12, rh - 24, item["left_n"])
            draw_animal_cluster(c, item["right_src"], x + half_w + 14, ry + 18, half_w - 12, rh - 24, item["right_n"])
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 8.5)
            prompt_txt = (
                f"Write GREATER number ({item['left_n']} or {item['right_n']}):"
                if ask_g
                else f"Write LESS number ({item['left_n']} or {item['right_n']}):"
            )
            c.drawString(x + 8, ry + 6, prompt_txt)
            draw_answer_box(
                c,
                x + w - 64,
                ry + (rh - 28) / 2.0,
                54,
                28,
                accent,
                "Answer",
                overlay_answer=item["answer"] if is_answer_overlay else None,
            )
            c.restoreState()

    elif t in ("addition", "subtraction"):
        rows = len(page.items)
        gap = 8.0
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
            bw, bh = 52.0, 32.0
            ans_x = x + w - bw - 10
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
            c.setFont("Helvetica-Bold", 18)
            c.drawCentredString(ans_x - 14, ry + rh / 2.0 - 6, "=")
            usable_w = (ans_x - 26) - (x + 10)
            part_w = (usable_w - 22) / 2.0
            draw_animal_cluster(c, item["left_src"], x + 10, ry + 7, part_w, rh - 14, item["left_n"])
            c.drawCentredString(x + 10 + part_w + 11, ry + rh / 2.0 - 6, op_sym)
            draw_animal_cluster(c, item["right_src"], x + 10 + part_w + 22, ry + 7, part_w, rh - 14, item["right_n"])
            c.restoreState()

    elif t in ("pattern", "science_pattern", "sel_pattern"):
        rows = len(page.items)
        gap = 8.0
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
            c.roundRect(panel_x, ry + 6, choice_panel_w, rh - 12, radius=6, stroke=1, fill=1)
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 8)
            c.drawCentredString(panel_x + choice_panel_w / 2.0, ry + rh - 15, "Circle the next picture:")

            seq = item["seq"]
            seq_w = (panel_x - 14) - (x + 10)
            slot_w = (seq_w - 6 * (len(seq) - 1)) / len(seq)
            for s_idx, src in enumerate(seq):
                sx = x + 10 + s_idx * (slot_w + 6)
                draw_animal_image(c, src, sx, ry + 10, slot_w, rh - 20)

            choices = item["choices"]
            labels = ["A", "B", "C"]
            correct_idx = item.get("correct_idx", 0)
            ch_w = (choice_panel_w - 24) / 3.0
            ch_h = rh - 26
            for c_idx, c_src in enumerate(choices):
                cx = panel_x + 6 + c_idx * (ch_w + 6)
                cy = ry + 8
                is_right = is_answer_overlay and (c_idx == correct_idx)
                c.setStrokeColor(colors.HexColor("#DC2626") if is_right else accent)
                c.setFillColor(colors.HexColor("#FEF2F2") if is_right else colors.white)
                c.setLineWidth(2.2 if is_right else 1.0)
                c.roundRect(cx, cy, ch_w, ch_h, radius=5, stroke=1, fill=1)
                c.setFillColor(colors.HexColor("#DC2626") if is_right else accent)
                c.setFont("Helvetica-Bold", 8)
                c.drawString(cx + 3, cy + ch_h - 10, labels[c_idx])
                draw_animal_image(c, c_src, cx + 3, cy + 3, ch_w - 6, ch_h - 14)
            c.restoreState()

    else:
        legend = page.extra.get("legend", [])
        legend_h = 78.0
        legend_y = top_y - legend_h
        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(tint)
        c.setLineWidth(1.2)
        c.roundRect(x, legend_y, w, legend_h, radius=8, stroke=1, fill=1)
        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(x + 10, legend_y + legend_h - 14, "Picture Value Key:")
        col_w = w / 3.0
        for idx, l_item in enumerate(legend):
            lx = x + idx * col_w + 10
            draw_animal_image(c, l_item["src"], lx, legend_y + 8, 40, 44)
            c.setFillColor(colors.HexColor("#0F172A"))
            c.setFont("Helvetica-Bold", 13)
            c.drawString(lx + 46, legend_y + 23, f"= {l_item['val']}")
        c.restoreState()

        grid_top = legend_y - 10.0
        grid_h = grid_top - (top_y - h)
        rows, cols = 3, 2
        gap = 8.0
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
            bw, bh = 50.0, 30.0
            bx, by = cx + cw - bw - 10, cy + (ch - bh) / 2.0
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
            eq_w = (bx - 12) - (cx + 10)
            item_w = (eq_w - 34) / 2.0
            draw_animal_image(c, item["left_src"], cx + 10, cy + 12, item_w, ch - 24)
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 15)
            c.drawCentredString(cx + 10 + item_w + 9, cy + ch / 2.0 - 5, item["op"])
            draw_animal_image(c, item["right_src"], cx + 10 + item_w + 18, cy + 12, item_w, ch - 24)
            c.drawCentredString(bx - 10, cy + ch / 2.0 - 5, "=")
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


def render_square_cover_png(
    cfg: WorksheetConfig,
    pages: list[PageData],
    worksheet_png_pages: list[bytes],
    categories_map: dict[str, list[Path]],
    size_px: int = 1200,
) -> bytes:
    bg_color = (248, 250, 252)
    navy = (15, 23, 42)
    accent = (30, 58, 138)
    crimson = (185, 28, 28)
    gold = (245, 158, 11)
    white = (255, 255, 255)

    font_badge = _load_pil_font(26, bold=True)
    font_hero = _load_pil_font(68, bold=True)
    font_sub = _load_pil_font(34, bold=True)
    font_sec = _load_pil_font(30, bold=True)
    font_list = _load_pil_font(25, bold=False)

    cover = Image.new("RGB", (size_px, size_px), bg_color)
    draw = ImageDraw.Draw(cover)

    draw.rounded_rectangle([36, 36, size_px - 36, 275], radius=28, fill=navy)
    draw.rounded_rectangle([64, 56, 390, 102], radius=14, fill=gold)
    draw.text((82, 65), "HAPPY PAWS LEARNING", fill=navy, font=font_badge)

    draw.rounded_rectangle([412, 56, 765, 102], radius=14, fill=crimson)
    draw.text((434, 65), "NO PREP PRINTABLE", fill=white, font=font_badge)

    grade_short = GRADE_LEVELS.get(cfg.grade_level, {}).get("grade_tag", cfg.grade_level)
    subj_label = cfg.subject if cfg.subject != "All Subjects (Mix & Match)" else "Multi-Subject"
    draw.text((64, 118), f"{grade_short} {subj_label}", fill=white, font=font_hero)
    draw.text(
        (64, 204),
        f"No Prep Printable • {len(pages)} Pages • {cfg.difficulty} • Answer Key",
        fill=(254, 240, 138),
        font=font_sub,
    )

    preview_top, preview_h = 300, 540
    card_w = (size_px - 112) // 2
    for idx in range(2):
        cx = 36 + idx * (card_w + 40)
        draw.rounded_rectangle(
            [cx, preview_top, cx + card_w, preview_top + preview_h],
            radius=18,
            fill=white,
            outline=accent,
            width=3,
        )
        if idx < len(worksheet_png_pages):
            pg_img = Image.open(io.BytesIO(worksheet_png_pages[idx])).convert("RGB")
            pg_img.thumbnail((card_w - 24, preview_h - 24))
            px = cx + (card_w - pg_img.width) // 2
            py = preview_top + (preview_h - pg_img.height) // 2
            cover.paste(pg_img, (px, py))

    topic_box_y = 865
    draw.rounded_rectangle(
        [36, topic_box_y, size_px - 36, size_px - 36],
        radius=24,
        fill=white,
        outline=(203, 213, 225),
        width=2,
    )
    unique_titles = []
    for p in pages:
        clean_t = p.title.split(" - ")[0].split(" (Practice")[0]
        if clean_t not in unique_titles:
            unique_titles.append(clean_t)

    draw.text((64, topic_box_y + 18), "NO PREP PRINTABLE — Included Topics:", fill=crimson, font=font_sec)
    col_x = [64, size_px // 2 + 12]
    for i, t_title in enumerate(unique_titles[:6]):
        draw.text((col_x[i % 2], topic_box_y + 60 + (i // 2) * 38), f"• {t_title}", fill=navy, font=font_list)

    pool = get_pool_for_categories(categories_map, cfg.selected_categories)
    if pool:
        try:
            st_img = Image.open(pool[0]).convert("RGBA")
            st_img.thumbnail((125, 125))
            cover.paste(
                st_img,
                (size_px - 180, size_px - 170),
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
• Varied layouts and fresh problem sets across pages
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
