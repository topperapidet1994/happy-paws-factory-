import io
import random
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


# ==============================================================================
# 1. Paths, Categories & Font Registration
# ==============================================================================
APP_DIR = Path(__file__).resolve().parent
SDCARD_DIR = Path("/sdcard/worksheet_factory")

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}

GRADE_LEVELS = {
    "Pre-K & Kindergarten (Ages 4-6)": {"min_n": 1, "max_n": 10, "max_add": 10, "grade_tag": "PreK-K"},
    "Grade 1 (Ages 6-7)": {"min_n": 1, "max_n": 15, "max_add": 15, "grade_tag": "1st Grade"},
    "Grade 2-3 (Ages 7-9)": {"min_n": 2, "max_n": 20, "max_add": 20, "grade_tag": "2nd-3rd Grade"},
}

DIFFICULTY_PROFILES = {
    "Easy": {"label": "Easy", "scale": 0.7, "rows_boost": 0},
    "Medium": {"label": "Medium", "scale": 1.0, "rows_boost": 0},
    "Challenge": {"label": "Challenge", "scale": 1.25, "rows_boost": 1},
}

TOPICS = {
    "counting": ("Counting & Number Sense", "Count the pictures in each box and write the number."),
    "comparing": ("Comparing Numbers (>, <, =)", "Count both sides and write >, <, or = in the middle box."),
    "matching": ("Match Pictures to Numbers", "Count the pictures on the left and match to the number on the right."),
    "greater_less": ("Greater Than or Less Than", "Compare the groups and write the requested number in the box."),
    "addition": ("Picture Addition", "Count and add both picture groups together, then write the sum."),
    "subtraction": ("Picture Subtraction", "Start with the first group, take away the second, and write what is left."),
    "pattern": ("Picture Patterns (Choose Picture)", "Look at the pattern and circle or mark the picture choice (A, B, or C) that comes next."),
    "picture_value": ("Picture Value Grid", "Use the picture values at the top to solve each row."),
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
class PageEditInstruction:
    page_num: int
    target_item: int | None = None
    note: str = ""
    override_count: int | None = None
    override_title: str | None = None
    override_instruction: str | None = None


@dataclass
class WorksheetConfig:
    grade_level: str = "Pre-K & Kindergarten (Ages 4-6)"
    difficulty: str = "Medium"
    selected_topics: list[str] = field(default_factory=lambda: list(TOPICS.keys()))
    selected_categories: list[str] = field(default_factory=list)
    total_pages: int = 25
    seed: int = 2026
    custom_prompt_note: str = ""
    page_edits: list[PageEditInstruction] = field(default_factory=list)


@dataclass
class PageSpec:
    page_num: int
    topic: str
    title: str
    instruction: str
    layout_id: int
    accent_hex: str
    tint_hex: str
    custom_note: str = ""
    edits: list[PageEditInstruction] = field(default_factory=list)


def register_display_font(custom_font_path: Path | str | None = None) -> str:
    font_name = "WorksheetDisplayFont"
    candidates: list[Path] = []
    if custom_font_path:
        candidates.append(Path(custom_font_path))

    for base in [APP_DIR, SDCARD_DIR]:
        candidates.extend([
            base / "fonts" / "KGPrimaryPenmanship.ttf",
            base / "KGPrimaryPenmanship.ttf",
        ])
        fonts_dir = base / "fonts"
        if fonts_dir.exists() and fonts_dir.is_dir():
            for ttf in sorted(fonts_dir.rglob("*.ttf")):
                if ttf not in candidates:
                    candidates.append(ttf)

    for fp in candidates:
        if fp and fp.exists() and fp.is_file():
            try:
                pdfmetrics.registerFont(TTFont(font_name, str(fp)))
                return font_name
            except Exception:
                continue
    return "Helvetica-Bold"


# ==============================================================================
# 2. Categorized Image Library Scanner
# ==============================================================================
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

    if selected_categories:
        target_cats = [c for c in selected_categories if c in categories_map]
    else:
        target_cats = list(categories_map.keys())

    for cat in target_cats:
        for p in categories_map.get(cat, []):
            rp = p.resolve()
            if rp not in seen:
                seen.add(rp)
                pool.append(p)
    return pool


def select_unique_page_sources(
    num_items: int,
    rng: random.Random,
    image_pool: list[Path],
) -> list[tuple[str, Path | None]]:
    selected: list[tuple[str, Path | None]] = []
    used_paths: set[Path] = set()

    shuffled = list(image_pool)
    rng.shuffle(shuffled)

    for img_path in shuffled:
        if len(selected) >= num_items:
            break
        rp = img_path.resolve()
        if rp not in used_paths:
            used_paths.add(rp)
            selected.append((img_path.stem, img_path))

    if len(selected) < num_items:
        used_keys = {k for k, _ in selected}
        fb_pool = list(FALLBACK_KEYS)
        rng.shuffle(fb_pool)
        for k in fb_pool:
            if len(selected) >= num_items:
                break
            if k not in used_keys:
                used_keys.add(k)
                selected.append((k, None))

    while len(selected) < num_items:
        selected.append((f"critter_{len(selected) + 1}", None))

    return selected


# ==============================================================================
# 3. Smart Prompt & Edit Parser
# ==============================================================================
def parse_smart_edit_instructions(raw_text: str) -> list[PageEditInstruction]:
    instructions: list[PageEditInstruction] = []
    if not raw_text or not raw_text.strip():
        return instructions

    lines = [ln.strip() for ln in re.split(r"[\n;]+", raw_text) if ln.strip()]
    for ln in lines:
        page_match = re.search(r"(?:หน้า|page)\s*(\d+)", ln, flags=re.IGNORECASE)
        item_match = re.search(r"(?:ข้อ|item|row|แถว)\s*(\d+)", ln, flags=re.IGNORECASE)
        num_match = re.search(r"(?:เลข|จำนวน|count|number)\s*(\d+)", ln, flags=re.IGNORECASE)

        p_num = int(page_match.group(1)) if page_match else 1
        t_item = int(item_match.group(1)) if item_match else None
        ov_count = int(num_match.group(1)) if num_match else None

        instructions.append(
            PageEditInstruction(
                page_num=max(1, p_num),
                target_item=t_item,
                note=ln,
                override_count=ov_count,
            )
        )
    return instructions


# ==============================================================================
# 4. Drawing Primitives (8.5 x 11 inch Letter Page & 1:1 Cover)
# ==============================================================================
def draw_fallback_animal(c: canvas.Canvas, key: str, x: float, y: float, w: float, h: float):
    c.saveState()
    c.setStrokeColor(colors.HexColor("#1E293B"))
    c.setFillColor(colors.HexColor("#E0F2FE"))
    c.setLineWidth(1.3)
    cx = x + w / 2.0
    cy = y + h / 2.0
    r = min(w, h) * 0.34
    c.circle(cx, cy, r * 0.82, stroke=1, fill=1)
    c.circle(cx - r * 0.62, cy + r * 0.62, r * 0.25, stroke=1, fill=1)
    c.circle(cx + r * 0.62, cy + r * 0.62, r * 0.25, stroke=1, fill=1)
    c.setFillColor(colors.HexColor("#0F172A"))
    c.circle(cx - r * 0.28, cy + r * 0.1, r * 0.09, stroke=0, fill=1)
    c.circle(cx + r * 0.28, cy + r * 0.1, r * 0.09, stroke=0, fill=1)
    c.restoreState()


def draw_animal_image(
    c: canvas.Canvas,
    key: str,
    img_path: Path | None,
    x: float,
    y: float,
    w: float,
    h: float,
):
    if w <= 4 or h <= 4:
        return
    if img_path is None or not img_path.exists():
        draw_fallback_animal(c, key, x, y, w, h)
        return
    try:
        reader = ImageReader(str(img_path))
        iw, ih = reader.getSize()
        if iw <= 0 or ih <= 0:
            draw_fallback_animal(c, key, x, y, w, h)
            return
        scale = min(w / iw, h / ih)
        dw = iw * scale
        dh = ih * scale
        dx = x + (w - dw) / 2.0
        dy = y + (h - dh) / 2.0
        c.drawImage(reader, dx, dy, width=dw, height=dh, mask="auto", preserveAspectRatio=True)
    except Exception:
        draw_fallback_animal(c, key, x, y, w, h)


def draw_animal_cluster(
    c: canvas.Canvas,
    key: str,
    img_path: Path | None,
    x: float,
    y: float,
    w: float,
    h: float,
    count: int,
):
    if count <= 0 or w <= 6 or h <= 6:
        return
    if count <= 1:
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

    gap_x = w * 0.04
    gap_y = h * 0.05
    slot_w = (w - gap_x * (cols - 1)) / cols
    slot_h = (h - gap_y * (rows - 1)) / rows

    for idx in range(count):
        r = idx // cols
        col = idx % cols
        items_in_row = min(cols, count - r * cols)
        row_w = items_in_row * slot_w + max(0, items_in_row - 1) * gap_x
        row_x = x + (w - row_w) / 2.0
        ix = row_x + col * (slot_w + gap_x)
        iy = y + h - (r + 1) * slot_h - r * gap_y
        draw_animal_image(c, key, img_path, ix, iy, slot_w, slot_h)


def draw_answer_box(
    c: canvas.Canvas,
    bx: float,
    by: float,
    bw: float,
    bh: float,
    accent: colors.Color,
    hint: str = "",
):
    c.saveState()
    c.setStrokeColor(accent)
    c.setFillColor(colors.white)
    c.setLineWidth(1.4)
    c.setDash([4, 2.5])
    c.roundRect(bx, by, bw, bh, radius=5, stroke=1, fill=1)
    c.setDash([])
    if hint:
        c.setFillColor(colors.HexColor("#64748B"))
        c.setFont("Helvetica", 7)
        c.drawCentredString(bx + bw / 2.0, by + bh + 2, hint)
    c.restoreState()


# ==============================================================================
# 5. Page Specs & Dynamic Topic Distribution
# ==============================================================================
def build_specs_from_config(cfg: WorksheetConfig) -> list[PageSpec]:
    rng = random.Random(cfg.seed)
    active_topics = [t for t in cfg.selected_topics if t in TOPICS] or list(TOPICS.keys())
    total_pages = max(4, min(40, int(cfg.total_pages)))

    topic_sequence: list[str] = []
    for idx in range(total_pages):
        topic_sequence.append(active_topics[idx % len(active_topics)])
    if len(active_topics) > 1:
        rng.shuffle(topic_sequence)

    edits_by_page: dict[int, list[PageEditInstruction]] = {}
    for ed in cfg.page_edits:
        edits_by_page.setdefault(ed.page_num, []).append(ed)

    specs: list[PageSpec] = []
    for p in range(1, total_pages + 1):
        t_key = topic_sequence[p - 1]
        base_title, base_inst = TOPICS[t_key]
        accent, tint = PALETTES[(p - 1 + rng.randint(0, 2)) % len(PALETTES)]
        p_edits = edits_by_page.get(p, [])

        title = base_title
        inst = base_inst
        for ed in p_edits:
            if ed.override_title:
                title = ed.override_title
            if ed.override_instruction:
                inst = ed.override_instruction

        specs.append(
            PageSpec(
                page_num=p,
                topic=t_key,
                title=title,
                instruction=inst,
                layout_id=p + rng.randint(0, 4),
                accent_hex=accent,
                tint_hex=tint,
                custom_note=cfg.custom_prompt_note.strip(),
                edits=p_edits,
            )
        )
    return specs


def _number_range(cfg: WorksheetConfig) -> tuple[int, int]:
    g = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Pre-K & Kindergarten (Ages 4-6)"])
    d = DIFFICULTY_PROFILES.get(cfg.difficulty, DIFFICULTY_PROFILES["Medium"])
    low = g["min_n"]
    high = max(low + 3, int(g["max_n"] * d["scale"]))
    return low, min(20, high)


# ==============================================================================
# 6. Topic Renderers
# ==============================================================================
def draw_frame_header_inst(
    c: canvas.Canvas,
    font_name: str,
    page_w: float,
    page_h: float,
    spec: PageSpec,
    badge_src: tuple[str, Path | None],
) -> tuple[float, float, float, float]:
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    margin_x = 0.36 * inch
    margin_top = 0.32 * inch
    margin_bottom = 0.36 * inch
    content_w = page_w - 2 * margin_x

    c.saveState()
    mode = spec.layout_id % 4
    c.setStrokeColor(accent)
    if mode == 0:
        c.setLineWidth(2.0)
        c.roundRect(14, 14, page_w - 28, page_h - 28, radius=12, stroke=1, fill=0)
    elif mode == 1:
        c.setLineWidth(1.6)
        c.rect(14, 14, page_w - 28, page_h - 28, stroke=1, fill=0)
        c.setDash([5, 3])
        c.rect(18.5, 18.5, page_w - 37, page_h - 37, stroke=1, fill=0)
    elif mode == 2:
        c.setLineWidth(2.2)
        c.roundRect(16, 16, page_w - 32, page_h - 32, radius=16, stroke=1, fill=0)
    else:
        c.setFillColor(accent)
        c.rect(14, page_h - 20, page_w - 28, 6, stroke=1, fill=1)
        c.rect(14, 14, page_w - 28, 6, stroke=1, fill=1)
        c.setLineWidth(1.1)
        c.line(14, 20, 14, page_h - 20)
        c.line(page_w - 14, 20, page_w - 14, page_h - 20)
    c.restoreState()

    header_h = 60.0
    hy = page_h - margin_top
    c.saveState()
    c.setStrokeColor(accent)
    c.setFillColor(tint)
    c.setLineWidth(1.2)
    c.roundRect(margin_x, hy - header_h, content_w, header_h, radius=8, stroke=1, fill=1)
    c.setFillColor(accent)
    c.setFont(font_name, 19)
    c.drawCentredString(margin_x + content_w / 2.0, hy - 25, spec.title)
    c.setFillColor(colors.HexColor("#1E293B"))
    c.setFont("Helvetica", 10)
    c.drawCentredString(
        margin_x + content_w / 2.0,
        hy - header_h + 11,
        "Name: _____________________________     Date: ___________________",
    )
    c.restoreState()

    inst_h = 26.0
    iy = hy - header_h - 6.0
    c.saveState()
    c.setStrokeColor(accent)
    c.setFillColor(colors.white)
    c.setLineWidth(1.0)
    c.roundRect(margin_x, iy - inst_h, content_w, inst_h, radius=6, stroke=1, fill=1)
    draw_animal_image(c, badge_src[0], badge_src[1], margin_x + 6, iy - inst_h + 3, inst_h - 6, inst_h - 6)
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(margin_x + inst_h + 4, iy - inst_h / 2.0 - 3.5, spec.instruction)
    c.restoreState()

    body_top = iy - inst_h - 8.0
    body_h = body_top - margin_bottom
    return margin_x, body_top, content_w, body_h


def render_counting(c, x, top_y, w, h, rng, pool, spec, cfg):
    low, high = _number_range(cfg)
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    rows, cols = (3, 3) if spec.layout_id % 2 == 0 else (2, 4)
    n = rows * cols
    sources = select_unique_page_sources(n, rng, pool)
    gap = 7.0
    cw = (w - gap * (cols - 1)) / cols
    ch = (h - gap * (rows - 1)) / rows

    for i in range(n):
        r, col = divmod(i, cols)
        cx = x + col * (cw + gap)
        cy = top_y - (r + 1) * ch - r * gap
        cnt = rng.randint(low, high)
        for ed in spec.edits:
            if ed.target_item == (i + 1) and ed.override_count is not None:
                cnt = max(1, min(20, ed.override_count))

        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(colors.white if i % 2 == 0 else tint)
        c.setLineWidth(1.2)
        c.roundRect(cx, cy, cw, ch, radius=8, stroke=1, fill=1)
        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(cx + 7, cy + ch - 13, f"{i + 1}.")

        bw = min(56.0, cw * 0.42)
        bh = min(30.0, ch * 0.22)
        bx = cx + (cw - bw) / 2.0
        by = cy + 7.0
        draw_answer_box(c, bx, by, bw, bh, accent, "Answer")
        draw_animal_cluster(
            c, sources[i][0], sources[i][1],
            cx + 8, by + bh + 12, cw - 16, ch - (by + bh + 12 - cy) - 16, cnt,
        )
        c.restoreState()


def render_comparing(c, x, top_y, w, h, rng, pool, spec, cfg):
    low, high = _number_range(cfg)
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    rows = 4 if spec.layout_id % 2 == 0 else 5
    sources = select_unique_page_sources(rows * 2, rng, pool)
    gap = 8.0
    rh = (h - gap * (rows - 1)) / rows

    for i in range(rows):
        ry = top_y - (i + 1) * rh - i * gap
        ln = rng.randint(low, high)
        rn = rng.randint(low, high)
        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(colors.white if i % 2 == 0 else tint)
        c.setLineWidth(1.2)
        c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)

        box_sz = min(40.0, rh * 0.48)
        mid_x = x + w / 2.0 - box_sz / 2.0
        mid_y = ry + (rh - box_sz) / 2.0
        draw_answer_box(c, mid_x, mid_y, box_sz, box_sz, accent, "> / < / =")

        left_w = (mid_x - 10) - (x + 10)
        right_x = mid_x + box_sz + 10
        right_w = (x + w - 10) - right_x
        draw_animal_cluster(c, sources[2 * i][0], sources[2 * i][1], x + 10, ry + 8, left_w, rh - 16, ln)
        draw_animal_cluster(c, sources[2 * i + 1][0], sources[2 * i + 1][1], right_x, ry + 8, right_w, rh - 16, rn)
        c.restoreState()


def render_matching(c, x, top_y, w, h, rng, pool, spec, cfg):
    low, high = _number_range(cfg)
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    rows = 5
    sources = select_unique_page_sources(rows, rng, pool)
    pool_nums = list(range(low, max(high, low + rows + 2) + 1))
    true_nums = rng.sample(pool_nums, min(rows, len(pool_nums)))
    right_nums = list(true_nums)
    rng.shuffle(right_nums)

    gap = 7.0
    rh = (h - gap * (rows - 1)) / rows
    left_w = w * 0.56
    right_w = w * 0.24

    for i in range(rows):
        ry = top_y - (i + 1) * rh - i * gap
        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(colors.white if i % 2 == 0 else tint)
        c.setLineWidth(1.1)
        c.roundRect(x, ry, left_w, rh, radius=7, stroke=1, fill=1)
        draw_animal_cluster(c, sources[i][0], sources[i][1], x + 8, ry + 6, left_w - 16, rh - 12, true_nums[i])

        rx = x + w - right_w
        c.setFillColor(tint)
        c.roundRect(rx, ry, right_w, rh, radius=7, stroke=1, fill=1)
        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 20)
        c.drawCentredString(rx + right_w / 2.0, ry + rh / 2.0 - 7, str(right_nums[i]))

        c.setFillColor(accent)
        c.circle(x + left_w + 14, ry + rh / 2.0, 4.0, stroke=1, fill=1)
        c.circle(rx - 14, ry + rh / 2.0, 4.0, stroke=1, fill=1)
        c.restoreState()


def render_greater_less(c, x, top_y, w, h, rng, pool, spec, cfg):
    low, high = _number_range(cfg)
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    rows = 4
    sources = select_unique_page_sources(rows * 2, rng, pool)
    gap = 8.0
    rh = (h - gap * (rows - 1)) / rows
    ask_greater = (spec.page_num % 2 == 0)

    for i in range(rows):
        ry = top_y - (i + 1) * rh - i * gap
        a, b = rng.sample(range(low, max(high, low + 3) + 1), 2)
        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(colors.white if i % 2 == 0 else tint)
        c.setLineWidth(1.2)
        c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)

        half_w = (w - 90) / 2.0
        draw_animal_cluster(c, sources[2 * i][0], sources[2 * i][1], x + 8, ry + 18, half_w - 12, rh - 24, a)
        draw_animal_cluster(c, sources[2 * i + 1][0], sources[2 * i + 1][1], x + half_w + 14, ry + 18, half_w - 12, rh - 24, b)

        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 8.5)
        c.drawString(x + 8, ry + 6, "Circle/Write Greater number:" if ask_greater else "Circle/Write Less number:")
        draw_answer_box(c, x + w - 64, ry + (rh - 28) / 2.0, 54, 28, accent, "Answer")
        c.restoreState()


def render_addition(c, x, top_y, w, h, rng, pool, spec, cfg):
    g = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Pre-K & Kindergarten (Ages 4-6)"])
    max_sum = g["max_add"]
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    rows = 5
    sources = select_unique_page_sources(rows * 2, rng, pool)
    gap = 7.0
    rh = (h - gap * (rows - 1)) / rows

    for i in range(rows):
        ry = top_y - (i + 1) * rh - i * gap
        a = rng.randint(1, max(2, max_sum // 2))
        b = rng.randint(1, max(2, max_sum - a))
        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(colors.white if i % 2 == 0 else tint)
        c.setLineWidth(1.2)
        c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)

        bw, bh = 52.0, 32.0
        ans_x = x + w - bw - 10
        ans_y = ry + (rh - bh) / 2.0
        draw_answer_box(c, ans_x, ans_y, bw, bh, accent, "Sum")

        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 18)
        c.drawCentredString(ans_x - 14, ry + rh / 2.0 - 6, "=")

        usable_w = (ans_x - 26) - (x + 10)
        part_w = (usable_w - 22) / 2.0
        draw_animal_cluster(c, sources[2 * i][0], sources[2 * i][1], x + 10, ry + 7, part_w, rh - 14, a)
        c.drawCentredString(x + 10 + part_w + 11, ry + rh / 2.0 - 6, "+")
        draw_animal_cluster(c, sources[2 * i + 1][0], sources[2 * i + 1][1], x + 10 + part_w + 22, ry + 7, part_w, rh - 14, b)
        c.restoreState()


def render_subtraction(c, x, top_y, w, h, rng, pool, spec, cfg):
    _, high = _number_range(cfg)
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    rows = 5
    sources = select_unique_page_sources(rows * 2, rng, pool)
    gap = 7.0
    rh = (h - gap * (rows - 1)) / rows

    for i in range(rows):
        ry = top_y - (i + 1) * rh - i * gap
        total = rng.randint(3, max(4, high))
        take = rng.randint(1, total - 1)
        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(colors.white if i % 2 == 0 else tint)
        c.setLineWidth(1.2)
        c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)

        bw, bh = 52.0, 32.0
        ans_x = x + w - bw - 10
        ans_y = ry + (rh - bh) / 2.0
        draw_answer_box(c, ans_x, ans_y, bw, bh, accent, "Left")

        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 18)
        c.drawCentredString(ans_x - 14, ry + rh / 2.0 - 6, "=")

        usable_w = (ans_x - 26) - (x + 10)
        part_w = (usable_w - 22) / 2.0
        draw_animal_cluster(c, sources[2 * i][0], sources[2 * i][1], x + 10, ry + 7, part_w, rh - 14, total)
        c.drawCentredString(x + 10 + part_w + 11, ry + rh / 2.0 - 6, "-")
        draw_animal_cluster(c, sources[2 * i + 1][0], sources[2 * i + 1][1], x + 10 + part_w + 22, ry + 7, part_w, rh - 14, take)
        c.restoreState()


def render_pattern_choices(c, x, top_y, w, h, rng, pool, spec):
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    rows = 5
    sources = select_unique_page_sources(rows * 3, rng, pool)
    if not sources:
        sources = [(k, None) for k in FALLBACK_KEYS]

    gap = 8.0
    rh = (h - gap * (rows - 1)) / rows

    for i in range(rows):
        ry = top_y - (i + 1) * rh - i * gap
        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(colors.white if i % 2 == 0 else tint)
        c.setLineWidth(1.2)
        c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)

        idx0 = (3 * i) % len(sources)
        idx1 = (3 * i + 1) % len(sources)
        idx2 = (3 * i + 2) % len(sources)
        if len(sources) >= 2 and idx1 == idx0:
            idx1 = (idx0 + 1) % len(sources)
        if len(sources) >= 3 and idx2 in (idx0, idx1):
            idx2 = (idx1 + 1) % len(sources)

        a, b, distractor = sources[idx0], sources[idx1], sources[idx2]
        if i % 2 == 0:
            seq = [a, b, a, b]
            correct = a
        else:
            seq = [a, a, b, a]
            correct = a if rng.random() < 0.5 else b

        choice_panel_w = w * 0.34
        panel_x = x + w - choice_panel_w - 8
        c.setStrokeColor(accent)
        c.setFillColor(tint)
        c.setLineWidth(1.0)
        c.roundRect(panel_x, ry + 6, choice_panel_w, rh - 12, radius=6, stroke=1, fill=1)

        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 8)
        c.drawCentredString(panel_x + choice_panel_w / 2.0, ry + rh - 15, "Pick the next picture:")

        slots = len(seq)
        seq_w = (panel_x - 14) - (x + 10)
        slot_w = (seq_w - 6 * (slots - 1)) / slots
        for s_idx, (sk, sp) in enumerate(seq):
            sx = x + 10 + s_idx * (slot_w + 6)
            draw_animal_image(c, sk, sp, sx, ry + 10, slot_w, rh - 20)

        choices = [correct, b if correct != b else a, distractor]
        rng.shuffle(choices)
        labels = ["A", "B", "C"]
        ch_w = (choice_panel_w - 24) / 3.0
        ch_h = rh - 26
        for c_idx, (ck, cp) in enumerate(choices):
            cx = panel_x + 6 + c_idx * (ch_w + 6)
            cy = ry + 8
            c.setStrokeColor(accent)
            c.setFillColor(colors.white)
            c.setLineWidth(1.0)
            c.roundRect(cx, cy, ch_w, ch_h, radius=5, stroke=1, fill=1)
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 7.5)
            c.drawString(cx + 3, cy + ch_h - 9, labels[c_idx])
            draw_animal_image(c, ck, cp, cx + 3, cy + 3, ch_w - 6, ch_h - 13)

        c.restoreState()


def render_picture_value(c, x, top_y, w, h, rng, pool, spec):
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)

    legend_h = 80.0
    legend_y = top_y - legend_h
    sources = select_unique_page_sources(4, rng, pool)
    vals = rng.sample(range(1, 7), 3)
    legend_items = list(zip(sources[:3], vals))

    c.saveState()
    c.setStrokeColor(accent)
    c.setFillColor(tint)
    c.setLineWidth(1.2)
    c.roundRect(x, legend_y, w, legend_h, radius=8, stroke=1, fill=1)
    c.setFillColor(accent)
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(x + 10, legend_y + legend_h - 14, "Picture Value Key:")

    col_w = w / 3.0
    for idx, ((k, p), v) in enumerate(legend_items):
        lx = x + idx * col_w + 10
        draw_animal_image(c, k, p, lx, legend_y + 8, 40, 44)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", 13)
        c.drawString(lx + 46, legend_y + 23, f"= {v}")
    c.restoreState()

    grid_top = legend_y - 10.0
    grid_h = grid_top - (top_y - h)
    rows, cols = 3, 2
    gap = 8.0
    cw = (w - gap * (cols - 1)) / cols
    ch = (grid_h - gap * (rows - 1)) / rows

    for idx in range(rows * cols):
        r, col = divmod(idx, cols)
        cx = x + col * (cw + gap)
        cy = grid_top - (r + 1) * ch - r * gap

        (k1, p1), v1 = legend_items[idx % 3]
        (k2, p2), v2 = legend_items[(idx + 1) % 3]
        is_add = (idx % 2 == 0)
        if not is_add and v1 < v2:
            (k1, p1), v1, (k2, p2), v2 = (k2, p2), v2, (k1, p1), v1

        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(colors.white)
        c.setLineWidth(1.2)
        c.roundRect(cx, cy, cw, ch, radius=8, stroke=1, fill=1)

        bw, bh = 50.0, 30.0
        bx = cx + cw - bw - 10
        by = cy + (ch - bh) / 2.0
        draw_answer_box(c, bx, by, bw, bh, accent, "Value")

        eq_w = (bx - 12) - (cx + 10)
        item_w = (eq_w - 34) / 2.0
        draw_animal_image(c, k1, p1, cx + 10, cy + 12, item_w, ch - 24)
        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 15)
        c.drawCentredString(cx + 10 + item_w + 9, cy + ch / 2.0 - 5, "+" if is_add else "-")
        draw_animal_image(c, k2, p2, cx + 10 + item_w + 18, cy + 12, item_w, ch - 24)
        c.drawCentredString(bx - 10, cy + ch / 2.0 - 5, "=")
        c.restoreState()


def render_page_body(c, x, top_y, w, h, rng, pool, spec, cfg):
    if spec.topic == "counting":
        render_counting(c, x, top_y, w, h, rng, pool, spec, cfg)
    elif spec.topic == "comparing":
        render_comparing(c, x, top_y, w, h, rng, pool, spec, cfg)
    elif spec.topic == "matching":
        render_matching(c, x, top_y, w, h, rng, pool, spec, cfg)
    elif spec.topic == "greater_less":
        render_greater_less(c, x, top_y, w, h, rng, pool, spec, cfg)
    elif spec.topic == "addition":
        render_addition(c, x, top_y, w, h, rng, pool, spec, cfg)
    elif spec.topic == "subtraction":
        render_subtraction(c, x, top_y, w, h, rng, pool, spec, cfg)
    elif spec.topic == "pattern":
        render_pattern_choices(c, x, top_y, w, h, rng, pool, spec)
    else:
        render_picture_value(c, x, top_y, w, h, rng, pool, spec)


# ==============================================================================
# 7. Full Worksheet PDF Generation (8.5 x 11 inch) & 1:1 Square Cover
# ==============================================================================
def build_worksheet_pdf_bytes(
    cfg: WorksheetConfig,
    categories_map: dict[str, list[Path]],
    custom_font_path: Path | str | None = None,
    page_subset: list[int] | None = None,
) -> tuple[bytes, list[PageSpec]]:
    font_name = register_display_font(custom_font_path=custom_font_path)
    rng = random.Random(cfg.seed)
    pool = get_pool_for_categories(categories_map, cfg.selected_categories)
    specs = build_specs_from_config(cfg)

    page_w, page_h = letter  # 8.5 x 11 inches
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.setTitle(f"Math Worksheets - {cfg.grade_level}")

    allowed_pages = set(page_subset) if page_subset else None

    for spec in specs:
        badge_src = select_unique_page_sources(1, rng, pool)[0]
        if allowed_pages is not None and spec.page_num not in allowed_pages:
            _ = select_unique_page_sources(12, rng, pool)
            continue

        mx, b_top, cw, bh = draw_frame_header_inst(c, font_name, page_w, page_h, spec, badge_src)
        render_page_body(c, mx, b_top, cw, bh, rng, pool, spec, cfg)

        c.saveState()
        c.setFillColor(colors.HexColor("#64748B"))
        c.setFont("Helvetica", 8.5)
        footer_txt = f"Page {spec.page_num} of {len(specs)} • {cfg.grade_level} • {cfg.difficulty}"
        if spec.custom_note:
            footer_txt += f" • Note: {spec.custom_note[:45]}"
        c.drawCentredString(page_w / 2.0, 16.0, footer_txt)
        c.restoreState()

        c.showPage()

    c.save()
    return buf.getvalue(), specs


def render_square_cover_png(
    cfg: WorksheetConfig,
    specs: list[PageSpec],
    worksheet_png_pages: list[bytes],
    categories_map: dict[str, list[Path]],
    size_px: int = 1200,
) -> bytes:
    bg_color = (248, 250, 252)
    navy = (15, 23, 42)
    accent = (30, 58, 138)
    gold = (245, 158, 11)
    white = (255, 255, 255)

    cover = Image.new("RGB", (size_px, size_px), bg_color)
    draw = ImageDraw.Draw(cover)

    draw.rounded_rectangle([36, 36, size_px - 36, 255], radius=28, fill=navy)
    draw.rounded_rectangle([64, 58, 360, 102], radius=14, fill=gold)
    draw.text((82, 68), "HAPPY PAWS LEARNING", fill=navy)

    grade_short = GRADE_LEVELS.get(cfg.grade_level, {}).get("grade_tag", cfg.grade_level)
    draw.text((64, 122), f"{grade_short} Math Worksheets", fill=white)
    draw.text(
        (64, 185),
        f"{len(specs)} Pages • {cfg.difficulty} • Unique Layouts & Answer Boxes",
        fill=(226, 232, 240),
    )

    preview_top = 285
    preview_h = 560
    card_w = (size_px - 112) // 2
    for idx in range(2):
        cx = 36 + idx * (card_w + 40)
        draw.rounded_rectangle([cx, preview_top, cx + card_w, preview_top + preview_h], radius=18, fill=white, outline=accent, width=3)
        if idx < len(worksheet_png_pages):
            pg_img = Image.open(io.BytesIO(worksheet_png_pages[idx])).convert("RGB")
            pg_img.thumbnail((card_w - 24, preview_h - 24))
            px = cx + (card_w - pg_img.width) // 2
            py = preview_top + (preview_h - pg_img.height) // 2
            cover.paste(pg_img, (px, py))

    topic_box_y = 875
    draw.rounded_rectangle([36, topic_box_y, size_px - 36, size_px - 36], radius=24, fill=white, outline=(203, 213, 225), width=2)
    unique_titles = []
    for s in specs:
        if s.title not in unique_titles:
            unique_titles.append(s.title)

    draw.text((64, topic_box_y + 22), "Included Topics:", fill=accent)
    col_x = [64, size_px // 2 + 12]
    for i, t_title in enumerate(unique_titles[:6]):
        tx = col_x[i % 2]
        ty = topic_box_y + 62 + (i // 2) * 38
        draw.text((tx, ty), f"• {t_title}", fill=navy)

    pool = get_pool_for_categories(categories_map, cfg.selected_categories)
    if pool:
        try:
            st_img = Image.open(pool[0]).convert("RGBA")
            st_img.thumbnail((130, 130))
            cover.paste(st_img, (size_px - 185, size_px - 175), st_img if st_img.mode == "RGBA" else None)
        except Exception:
            pass

    out_buf = io.BytesIO()
    cover.save(out_buf, format="PNG", optimize=True)
    return out_buf.getvalue()


# ==============================================================================
# 8. 4-Page TpT Preview Builder (PDF + PNGs + ZIP) & TpT Listing Generator
# ==============================================================================
def select_4_preview_pages(specs: list[PageSpec]) -> list[int]:
    if len(specs) <= 4:
        return [s.page_num for s in specs]

    picked: list[int] = []
    seen_topics: set[str] = set()
    for s in specs:
        if s.topic not in seen_topics:
            seen_topics.add(s.topic)
            picked.append(s.page_num)
        if len(picked) == 4:
            break

    if len(picked) < 4:
        step = max(1, len(specs) // 4)
        for p in range(1, len(specs) + 1, step):
            if p not in picked:
                picked.append(p)
            if len(picked) == 4:
                break

    return sorted(picked[:4])


def build_tpt_listing_kit(cfg: WorksheetConfig, specs: list[PageSpec]) -> dict[str, str]:
    grade_info = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Pre-K & Kindergarten (Ages 4-6)"])
    grade_tag = grade_info["grade_tag"]
    topic_names = []
    for s in specs:
        if s.title not in topic_names:
            topic_names.append(s.title)

    topics_bullet = "\n".join(f"• {t}" for t in topic_names)
    title = (
        f"{grade_tag} Math Worksheets | {len(specs)} Pages {cfg.difficulty} Practice "
        f"(Counting, Addition, Subtraction, Patterns & More)"
    )[:100]

    tags = ", ".join([
        f"{grade_tag.lower()} math",
        "math worksheets",
        "counting worksheets",
        "addition and subtraction",
        "picture patterns",
        "comparing numbers",
        "morning work",
        "math centers",
        "homeschool math",
        "printable math",
        cfg.difficulty.lower(),
        "happy paws learning",
    ])

    description = f"""Boost early math confidence with this {len(specs)}-page {grade_tag} Math Worksheets packet ({cfg.difficulty} level), formatted on standard 8.5" x 11" pages with a unique layout on every page and clear answer boxes!

WHAT IS INCLUDED ({len(specs)} PAGES):
{topics_bullet}

KEY FEATURES:
• Standard US Letter size (8.5" x 11") — easy to print for classroom, homework, or homeschooling
• Fresh layout design on every page to keep students engaged
• Clear answer boxes and picture choices (including picture pattern selection)
• Designed for centers, independent practice, review, and intervention

GREAT FOR:
• Morning work & bell ringers
• Math rotations & small-group centers
• Sub plans & extra practice
• Homeschool & tutoring"""

    return {
        "title": title,
        "tags": tags,
        "description": description,
    }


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
        zf.writestr(f"full_worksheet_8.5x11_seed_{seed}.pdf", full_pdf)
        zf.writestr(f"tpt_4_page_preview_seed_{seed}.pdf", preview_pdf)
        zf.writestr("cover_1x1_square.png", cover_png)
        for p_num, png_b in preview_pngs:
            zf.writestr(f"tpt_preview_page_{p_num}.png", png_b)
        zf.writestr(
            "tpt_listing_details.txt",
            f"TITLE:\n{listing_kit['title']}\n\nTAGS:\n{listing_kit['tags']}\n\nDESCRIPTION:\n{listing_kit['description']}\n",
        )
    return zbuf.getvalue()
