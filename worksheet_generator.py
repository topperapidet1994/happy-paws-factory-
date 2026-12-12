import random
from dataclasses import dataclass
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas


# ==============================================================================
# 1. Paths and Font Discovery (Project Dir + /sdcard/worksheet_factory)
# ==============================================================================
APP_DIR = Path(__file__).resolve().parent
SDCARD_DIR = Path("/sdcard/worksheet_factory")
DEFAULT_OUTPUT_PDF = SDCARD_DIR / "output" / "math_25_pages_unique_layouts_en.pdf"

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}

DEFAULT_IMAGE_DIRS = [
    APP_DIR / "assets" / "animals" / "color",
    APP_DIR / "assets" / "animals",
    APP_DIR / "assets",
    APP_DIR / "images",
    SDCARD_DIR / "assets" / "animals" / "color",
    SDCARD_DIR / "assets" / "animals",
    SDCARD_DIR / "assets",
    SDCARD_DIR / "images",
    SDCARD_DIR,
]

DEFAULT_FONT_CANDIDATES = [
    APP_DIR / "fonts" / "KGPrimaryPenmanship.ttf",
    APP_DIR / "KGPrimaryPenmanship.ttf",
    SDCARD_DIR / "fonts" / "KGPrimaryPenmanship.ttf",
    SDCARD_DIR / "KGPrimaryPenmanship.ttf",
    APP_DIR / "fonts" / "Fredoka-Regular.ttf",
    APP_DIR / "fonts" / "Nunito-Regular.ttf",
    SDCARD_DIR / "fonts" / "Fredoka-Regular.ttf",
    SDCARD_DIR / "fonts" / "Nunito-Regular.ttf",
]

FALLBACK_KEYS = [
    "dolphin",
    "cat",
    "bear",
    "dinosaur",
    "turtle",
    "dog",
    "elephant",
    "lion",
    "frog",
    "owl",
    "fox",
    "rabbit",
    "panda",
    "monkey",
    "penguin",
    "duck",
    "koala",
    "giraffe",
]


def register_display_font(custom_font_path: Path | str | None = None) -> str:
    """Register a TTF font if available, falling back cleanly to Helvetica-Bold."""
    font_name = "WorksheetDisplayFont"
    candidates: list[Path] = []
    if custom_font_path:
        candidates.append(Path(custom_font_path))
    candidates.extend(DEFAULT_FONT_CANDIDATES)

    for folder in [APP_DIR / "fonts", SDCARD_DIR / "fonts"]:
        if folder.exists() and folder.is_dir():
            for ttf in sorted(folder.rglob("*.ttf")):
                if ttf not in candidates:
                    candidates.append(ttf)

    for font_path in candidates:
        if font_path and font_path.exists() and font_path.is_file():
            try:
                pdfmetrics.registerFont(TTFont(font_name, str(font_path)))
                return font_name
            except Exception:
                continue
    return "Helvetica-Bold"


# ==============================================================================
# 2. Image Scanning & Unique Per-Page Selection
# ==============================================================================
def scan_color_animal_files(extra_image_dirs: list[Path | str] | None = None) -> list[Path]:
    """Scan image files without duplicates across configured/uploaded directories."""
    search_dirs: list[Path] = []
    if extra_image_dirs:
        for d in extra_image_dirs:
            if d:
                search_dirs.append(Path(d))
    search_dirs.extend(DEFAULT_IMAGE_DIRS)

    seen_resolved: set[Path] = set()
    files: list[Path] = []

    for folder in search_dirs:
        if not folder.exists() or not folder.is_dir():
            continue
        for p in sorted(folder.rglob("*"), key=lambda x: str(x).lower()):
            if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS:
                rp = p.resolve()
                if rp not in seen_resolved:
                    seen_resolved.add(rp)
                    files.append(p)
    return files


def select_unique_page_sources(
    num_items: int,
    rng: random.Random,
    color_files: list[Path],
) -> list[tuple[str, Path | None]]:
    """
    Pick up to `num_items` distinct image sources for a single page so images do not
    repeat within the same page whenever enough unique images exist.
    """
    selected: list[tuple[str, Path | None]] = []
    used_paths: set[Path] = set()

    shuffled_files = list(color_files)
    rng.shuffle(shuffled_files)

    for img_path in shuffled_files:
        if len(selected) >= num_items:
            break
        rp = img_path.resolve()
        if rp not in used_paths:
            used_paths.add(rp)
            selected.append((img_path.stem, img_path))

    if len(selected) < num_items:
        used_keys = {k for k, _ in selected}
        fallback_pool = list(FALLBACK_KEYS)
        rng.shuffle(fallback_pool)
        for key in fallback_pool:
            if len(selected) >= num_items:
                break
            if key not in used_keys:
                used_keys.add(key)
                selected.append((key, None))

    while len(selected) < num_items:
        selected.append((f"animal_{len(selected) + 1}", None))

    return selected


def draw_fallback_animal(c: canvas.Canvas, key: str, x: float, y: float, w: float, h: float):
    c.saveState()
    c.setStrokeColor(colors.HexColor("#1E293B"))
    c.setFillColor(colors.HexColor("#E0F2FE"))
    c.setLineWidth(1.3)

    cx = x + w / 2.0
    cy = y + h / 2.0
    r = min(w, h) * 0.34

    if key in ("cat", "lion", "owl", "fox"):
        c.circle(cx, cy - r * 0.05, r * 0.82, stroke=1, fill=1)
        c.line(cx - r * 0.72, cy + r * 0.25, cx - r * 0.52, cy + r * 0.95)
        c.line(cx - r * 0.52, cy + r * 0.95, cx - r * 0.15, cy + r * 0.58)
        c.line(cx + r * 0.72, cy + r * 0.25, cx + r * 0.52, cy + r * 0.95)
        c.line(cx + r * 0.52, cy + r * 0.95, cx + r * 0.15, cy + r * 0.58)
    elif key == "turtle":
        c.arc(cx - r * 0.85, cy - r * 0.65, cx + r * 0.85, cy + r * 0.55, 0, 180)
        c.line(cx - r * 0.85, cy - r * 0.05, cx + r * 0.85, cy - r * 0.05)
        c.circle(cx + r * 0.85, cy - r * 0.05, r * 0.30, stroke=1, fill=1)
    elif key == "dinosaur":
        c.ellipse(cx - r * 0.75, cy - r * 0.45, cx + r * 0.55, cy + r * 0.35, stroke=1, fill=1)
        c.circle(cx + r * 0.65, cy + r * 0.45, r * 0.35, stroke=1, fill=1)
    else:
        c.circle(cx, cy, r * 0.80, stroke=1, fill=1)
        c.circle(cx - r * 0.65, cy + r * 0.65, r * 0.26, stroke=1, fill=1)
        c.circle(cx + r * 0.65, cy + r * 0.65, r * 0.26, stroke=1, fill=1)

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
        draw_w = iw * scale
        draw_h = ih * scale
        draw_x = x + (w - draw_w) / 2.0
        draw_y = y + (h - draw_h) / 2.0
        c.drawImage(
            reader,
            draw_x,
            draw_y,
            width=draw_w,
            height=draw_h,
            mask="auto",
            preserveAspectRatio=True,
        )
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
    elif count in (7, 8, 9):
        rows, cols = (3, 3)
    else:
        rows, cols = (3, 4)

    gap_x = w * 0.05
    gap_y = h * 0.06
    slot_w = (w - gap_x * (cols - 1)) / cols
    slot_h = (h - gap_y * (rows - 1)) / rows

    for idx in range(count):
        r = idx // cols
        col = idx % cols
        items_in_row = min(cols, count - r * cols)
        row_total_w = items_in_row * slot_w + max(0, items_in_row - 1) * gap_x
        row_start_x = x + (w - row_total_w) / 2.0
        ix = row_start_x + col * (slot_w + gap_x)
        iy = y + h - (r + 1) * slot_h - r * gap_y
        draw_animal_image(c, key, img_path, ix, iy, slot_w, slot_h)


# ==============================================================================
# 3. 25 Unique Page Specifications Mapped to Requested Topics
# ==============================================================================
@dataclass(frozen=True)
class PageSpec:
    page_num: int
    topic: str
    title: str
    instruction: str
    layout_id: int
    accent_hex: str
    tint_hex: str


PALETTES = [
    ("#0F172A", "#F8FAFC"),
    ("#1E3A8A", "#EFF6FF"),
    ("#14532D", "#F0FDF4"),
    ("#7C2D12", "#FFF7ED"),
    ("#4C1D95", "#F5F3FF"),
    ("#0E7490", "#ECFEFF"),
    ("#831843", "#FDF2F8"),
    ("#713F12", "#FEFCE8"),
    ("#115E59", "#F0FDFA"),
    ("#312E81", "#EEF2FF"),
]


def get_topic_for_page(page_num: int) -> tuple[str, str, str]:
    if 1 <= page_num <= 2:
        return (
            "counting",
            "Counting Worksheet",
            "Count the animals in each box and write the number in the answer box.",
        )
    if 3 <= page_num <= 5:
        return (
            "comparing",
            "Comparing Numbers",
            "Count each group of animals and compare the numbers (write >, <, or = in the box).",
        )
    if 6 <= page_num <= 7:
        return (
            "matching",
            "Match Pictures to Numbers",
            "Count the animals on the left and draw a line to match the correct number on the right.",
        )
    if 8 <= page_num <= 10:
        return (
            "greater_less",
            "Greater Than or Less Than",
            "Count both groups and write the requested number in the answer box.",
        )
    if 11 <= page_num <= 15:
        return (
            "addition",
            "Animal Addition",
            "Count the animals in both groups, add them together, and write the total in the box.",
        )
    if 16 <= page_num <= 20:
        return (
            "subtraction",
            "Animal Subtraction",
            "Start with the first group, subtract the second group, and write the answer in the box.",
        )
    if 21 <= page_num <= 23:
        return (
            "pattern",
            "Picture Patterns",
            "Look at the animal pattern in each row and draw or write the next animal in the box.",
        )
    return (
        "picture_value",
        "Picture Value Grid",
        "Use the given animal values at the top and solve the table equations to find each value.",
    )


def build_25_page_specs() -> list[PageSpec]:
    specs: list[PageSpec] = []
    for p in range(1, 26):
        topic, title, instruction = get_topic_for_page(p)
        accent, tint = PALETTES[(p - 1) % len(PALETTES)]
        specs.append(
            PageSpec(
                page_num=p,
                topic=topic,
                title=title,
                instruction=instruction,
                layout_id=p,
                accent_hex=accent,
                tint_hex=tint,
            )
        )
    return specs


# ==============================================================================
# 4. Page Frame, Header, Instruction & Answer Box Helpers
# ==============================================================================
def draw_unique_page_frame(c: canvas.Canvas, page_w: float, page_h: float, spec: PageSpec):
    c.saveState()
    accent = colors.HexColor(spec.accent_hex)
    m = 14.0
    mode = spec.layout_id % 5

    if mode == 1:
        c.setStrokeColor(accent)
        c.setLineWidth(2.0)
        c.roundRect(m, m, page_w - 2 * m, page_h - 2 * m, radius=12, stroke=1, fill=0)
        c.setLineWidth(0.9)
        c.roundRect(m + 4.5, m + 4.5, page_w - 2 * (m + 4.5), page_h - 2 * (m + 4.5), radius=9, stroke=1, fill=0)
    elif mode == 2:
        c.setStrokeColor(accent)
        c.setLineWidth(1.6)
        c.rect(m, m, page_w - 2 * m, page_h - 2 * m, stroke=1, fill=0)
        c.setDash([5, 3])
        c.setLineWidth(1.0)
        c.rect(m + 4.5, m + 4.5, page_w - 2 * (m + 4.5), page_h - 2 * (m + 4.5), stroke=1, fill=0)
    elif mode == 3:
        c.setStrokeColor(accent)
        c.setLineWidth(2.5)
        arm = 22.0
        x0, y0, x1, y1 = m, m, page_w - m, page_h - m
        for bx, by, dx, dy in [(x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)]:
            c.line(bx, by, bx + dx * arm, by)
            c.line(bx, by, bx, by + dy * arm)
        c.setStrokeColor(colors.HexColor("#CBD5E1"))
        c.setLineWidth(0.8)
        c.rect(m + 3.5, m + 3.5, page_w - 2 * (m + 3.5), page_h - 2 * (m + 3.5), stroke=1, fill=0)
    elif mode == 4:
        c.setStrokeColor(accent)
        c.setLineWidth(2.2)
        c.roundRect(m + 2, m + 2, page_w - 2 * (m + 2), page_h - 2 * (m + 2), radius=15, stroke=1, fill=0)
    else:
        c.setStrokeColor(accent)
        c.setFillColor(accent)
        c.rect(m, page_h - m - 5, page_w - 2 * m, 5, stroke=1, fill=1)
        c.rect(m, m, page_w - 2 * m, 5, stroke=1, fill=1)
        c.setLineWidth(1.1)
        c.line(m, m + 5, m, page_h - m - 5)
        c.line(page_w - m, m + 5, page_w - m, page_h - m - 5)

    c.restoreState()


def draw_unique_header(
    c: canvas.Canvas,
    font_name: str,
    x: float,
    y: float,
    w: float,
    h: float,
    spec: PageSpec,
) -> float:
    c.saveState()
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    hmode = (spec.layout_id + 1) % 4

    if hmode == 1:
        c.setStrokeColor(accent)
        c.setFillColor(tint)
        c.setLineWidth(1.3)
        c.roundRect(x, y - h, w, h, radius=8, stroke=1, fill=1)
        c.setFillColor(accent)
        c.setFont(font_name, 20)
        c.drawCentredString(x + w / 2.0, y - 27, spec.title)
        c.setFillColor(colors.HexColor("#1E293B"))
        c.setFont("Helvetica", 10.5)
        c.drawCentredString(x + w / 2.0, y - h + 11, "Name: ______________________________    Date: ___________________")
    elif hmode == 2:
        lw = w * 0.55
        rw = w - lw - 8
        c.setStrokeColor(accent)
        c.setFillColor(accent)
        c.roundRect(x, y - h, lw, h, radius=7, stroke=1, fill=1)
        c.setFillColor(colors.white)
        c.setFont(font_name, 18)
        c.drawCentredString(x + lw / 2.0, y - h / 2.0 - 6, spec.title)

        c.setFillColor(tint)
        c.roundRect(x + lw + 8, y - h, rw, h, radius=7, stroke=1, fill=1)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica", 10)
        c.drawString(x + lw + 16, y - 23, "Name: _____________________")
        c.drawString(x + lw + 16, y - 44, "Date: ______________________")
    elif hmode == 3:
        c.setFillColor(accent)
        c.setFont(font_name, 21)
        c.drawString(x + 4, y - 25, spec.title)
        c.setStrokeColor(accent)
        c.setLineWidth(2.0)
        c.line(x, y - 31, x + w, y - 31)
        c.setFillColor(colors.HexColor("#1E293B"))
        c.setFont("Helvetica", 10.5)
        c.drawString(x + 4, y - 49, "Name: __________________________________")
        c.drawRightString(x + w - 4, y - 49, "Date: _________________")
    else:
        pill_w = min(w * 0.72, 340)
        pill_h = 30
        c.setStrokeColor(accent)
        c.setFillColor(accent)
        c.roundRect(x + (w - pill_w) / 2.0, y - pill_h, pill_w, pill_h, radius=15, stroke=1, fill=1)
        c.setFillColor(colors.white)
        c.setFont(font_name, 17)
        c.drawCentredString(x + w / 2.0, y - 20, spec.title)
        c.setFillColor(colors.HexColor("#1E293B"))
        c.setFont("Helvetica", 10.5)
        c.drawCentredString(x + w / 2.0, y - h + 10, "Name: ______________________________    Date: ___________________")

    c.restoreState()
    return y - h


def draw_unique_instruction(
    c: canvas.Canvas,
    x: float,
    y: float,
    w: float,
    h: float,
    spec: PageSpec,
    badge_key: str,
    badge_path: Path | None,
) -> float:
    c.saveState()
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    imode = (spec.layout_id + 2) % 3

    if imode == 1:
        c.setStrokeColor(accent)
        c.setFillColor(tint)
        c.setLineWidth(1.0)
        c.roundRect(x, y - h, w, h, radius=6, stroke=1, fill=1)
        draw_animal_image(c, badge_key, badge_path, x + 7, y - h + 4, h - 8, h - 8)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", 10)
        c.drawString(x + h + 4, y - h / 2.0 - 3.5, spec.instruction)
    elif imode == 2:
        c.setFillColor(accent)
        c.rect(x, y - h, 5, h, stroke=0, fill=1)
        c.setFillColor(tint)
        c.rect(x + 5, y - h, w - 5, h, stroke=0, fill=1)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", 10)
        c.drawString(x + 12, y - h / 2.0 - 3.5, spec.instruction)
        draw_animal_image(c, badge_key, badge_path, x + w - h, y - h + 4, h - 8, h - 8)
    else:
        c.setStrokeColor(accent)
        c.setLineWidth(1.0)
        c.setDash([3, 2])
        c.roundRect(x, y - h, w, h, radius=5, stroke=1, fill=0)
        c.setDash([])
        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 10)
        c.drawCentredString(x + w / 2.0, y - h / 2.0 - 3.5, spec.instruction)

    c.restoreState()
    return y - h


def draw_box(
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
# 5. Topic-Specific Page Renderers (Pages 1..25, Safe Against Small Image Pools)
# ==============================================================================
def render_counting_page(
    c: canvas.Canvas,
    x: float,
    top_y: float,
    w: float,
    h: float,
    rng: random.Random,
    files: list[Path],
    spec: PageSpec,
):
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    rows, cols = (3, 3) if spec.page_num == 1 else (2, 4)
    n = rows * cols
    sources = select_unique_page_sources(n, rng, files)
    counts = [rng.randint(1, 10) for _ in range(n)]
    gap = 7.0
    cw = (w - gap * (cols - 1)) / cols
    ch = (h - gap * (rows - 1)) / rows

    for i in range(n):
        r, col = divmod(i, cols)
        cx = x + col * (cw + gap)
        cy = top_y - (r + 1) * ch - r * gap
        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(colors.white if i % 2 == 0 else tint)
        c.setLineWidth(1.2)
        c.roundRect(cx, cy, cw, ch, radius=8, stroke=1, fill=1)
        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 9.5)
        c.drawString(cx + 7, cy + ch - 13, f"{i + 1}.")

        bw = min(58.0, cw * 0.42)
        bh = min(32.0, ch * 0.22)
        if spec.page_num == 1:
            bx = cx + (cw - bw) / 2.0
            by = cy + 7.0
            draw_box(c, bx, by, bw, bh, accent, "Number")
            draw_animal_cluster(
                c,
                sources[i][0],
                sources[i][1],
                cx + 8,
                by + bh + 12,
                cw - 16,
                ch - (by + bh + 12 - cy) - 16,
                counts[i],
            )
        else:
            bx = cx + cw - bw - 7.0
            by = cy + (ch - bh) / 2.0
            draw_box(c, bx, by, bw, bh, accent, "Number")
            draw_animal_cluster(
                c,
                sources[i][0],
                sources[i][1],
                cx + 8,
                cy + 8,
                (bx - 8) - (cx + 8),
                ch - 24,
                counts[i],
            )
        c.restoreState()


def render_comparing_page(
    c: canvas.Canvas,
    x: float,
    top_y: float,
    w: float,
    h: float,
    rng: random.Random,
    files: list[Path],
    spec: PageSpec,
):
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    rows = 4 if spec.page_num == 3 else (5 if spec.page_num == 4 else 3)
    sources = select_unique_page_sources(rows * 2, rng, files)
    gap = 8.0
    rh = (h - gap * (rows - 1)) / rows

    for i in range(rows):
        ry = top_y - (i + 1) * rh - i * gap
        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(colors.white if i % 2 == 0 else tint)
        c.setLineWidth(1.2)
        c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)

        left_n = rng.randint(1, 9)
        right_n = rng.randint(1, 9)
        k1, p1 = sources[2 * i]
        k2, p2 = sources[2 * i + 1]

        box_sz = min(40.0, rh * 0.48)
        mid_x = x + w / 2.0 - box_sz / 2.0
        mid_y = ry + (rh - box_sz) / 2.0
        draw_box(c, mid_x, mid_y, box_sz, box_sz, accent, "> / < / =")

        left_w = (mid_x - 10) - (x + 10)
        right_x = mid_x + box_sz + 10
        right_w = (x + w - 10) - right_x

        draw_animal_cluster(c, k1, p1, x + 10, ry + 8, left_w, rh - 16, left_n)
        draw_animal_cluster(c, k2, p2, right_x, ry + 8, right_w, rh - 16, right_n)
        c.restoreState()


def render_matching_page(
    c: canvas.Canvas,
    x: float,
    top_y: float,
    w: float,
    h: float,
    rng: random.Random,
    files: list[Path],
    spec: PageSpec,
):
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    count_rows = 5 if spec.page_num == 6 else 6
    sources = select_unique_page_sources(count_rows, rng, files)
    true_nums = rng.sample(range(1, 10), count_rows)
    right_nums = list(true_nums)
    rng.shuffle(right_nums)

    gap = 7.0
    rh = (h - gap * (count_rows - 1)) / count_rows
    left_w = w * 0.56
    right_w = w * 0.24

    for i in range(count_rows):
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


def render_greater_less_page(
    c: canvas.Canvas,
    x: float,
    top_y: float,
    w: float,
    h: float,
    rng: random.Random,
    files: list[Path],
    spec: PageSpec,
):
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    rows = 4
    sources = select_unique_page_sources(rows * 2, rng, files)
    gap = 8.0
    rh = (h - gap * (rows - 1)) / rows
    ask_greater = (spec.page_num % 2 == 0)

    for i in range(rows):
        ry = top_y - (i + 1) * rh - i * gap
        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(colors.white if i % 2 == 0 else tint)
        c.setLineWidth(1.2)
        c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)

        a, b = rng.sample(range(1, 10), 2)
        k1, p1 = sources[2 * i]
        k2, p2 = sources[2 * i + 1]

        half_w = (w - 90) / 2.0
        draw_animal_cluster(c, k1, p1, x + 8, ry + 18, half_w - 12, rh - 24, a)
        draw_animal_cluster(c, k2, p2, x + half_w + 14, ry + 18, half_w - 12, rh - 24, b)

        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 8.5)
        prompt = "Greater number:" if ask_greater else "Less number:"
        c.drawString(x + 8, ry + 6, prompt)

        bw, bh = 54.0, 28.0
        draw_box(c, x + w - bw - 10, ry + (rh - bh) / 2.0, bw, bh, accent, "Answer")
        c.restoreState()


def render_addition_page(
    c: canvas.Canvas,
    x: float,
    top_y: float,
    w: float,
    h: float,
    rng: random.Random,
    files: list[Path],
    spec: PageSpec,
):
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    rows = 5
    sources = select_unique_page_sources(rows * 2, rng, files)
    gap = 7.0
    rh = (h - gap * (rows - 1)) / rows

    for i in range(rows):
        ry = top_y - (i + 1) * rh - i * gap
        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(colors.white if i % 2 == 0 else tint)
        c.setLineWidth(1.2)
        c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)

        a = rng.randint(1, 5)
        b = rng.randint(1, 5)
        k1, p1 = sources[2 * i]
        k2, p2 = sources[2 * i + 1]

        bw, bh = 52.0, 32.0
        ans_x = x + w - bw - 10
        ans_y = ry + (rh - bh) / 2.0
        draw_box(c, ans_x, ans_y, bw, bh, accent, "Sum")

        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 18)
        c.drawCentredString(ans_x - 14, ry + rh / 2.0 - 6, "=")

        usable_w = (ans_x - 26) - (x + 10)
        part_w = (usable_w - 22) / 2.0
        draw_animal_cluster(c, k1, p1, x + 10, ry + 7, part_w, rh - 14, a)
        c.drawCentredString(x + 10 + part_w + 11, ry + rh / 2.0 - 6, "+")
        draw_animal_cluster(c, k2, p2, x + 10 + part_w + 22, ry + 7, part_w, rh - 14, b)
        c.restoreState()


def render_subtraction_page(
    c: canvas.Canvas,
    x: float,
    top_y: float,
    w: float,
    h: float,
    rng: random.Random,
    files: list[Path],
    spec: PageSpec,
):
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    rows = 5
    sources = select_unique_page_sources(rows * 2, rng, files)
    gap = 7.0
    rh = (h - gap * (rows - 1)) / rows

    for i in range(rows):
        ry = top_y - (i + 1) * rh - i * gap
        c.saveState()
        c.setStrokeColor(accent)
        c.setFillColor(colors.white if i % 2 == 0 else tint)
        c.setLineWidth(1.2)
        c.roundRect(x, ry, w, rh, radius=8, stroke=1, fill=1)

        total = rng.randint(3, 9)
        take = rng.randint(1, total - 1)
        k1, p1 = sources[2 * i]
        k2, p2 = sources[2 * i + 1]

        bw, bh = 52.0, 32.0
        ans_x = x + w - bw - 10
        ans_y = ry + (rh - bh) / 2.0
        draw_box(c, ans_x, ans_y, bw, bh, accent, "Left")

        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 18)
        c.drawCentredString(ans_x - 14, ry + rh / 2.0 - 6, "=")

        usable_w = (ans_x - 26) - (x + 10)
        part_w = (usable_w - 22) / 2.0
        draw_animal_cluster(c, k1, p1, x + 10, ry + 7, part_w, rh - 14, total)
        c.drawCentredString(x + 10 + part_w + 11, ry + rh / 2.0 - 6, "-")
        draw_animal_cluster(c, k2, p2, x + 10 + part_w + 22, ry + 7, part_w, rh - 14, take)
        c.restoreState()


def render_pattern_page(
    c: canvas.Canvas,
    x: float,
    top_y: float,
    w: float,
    h: float,
    rng: random.Random,
    files: list[Path],
    spec: PageSpec,
):
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)
    rows = 6
    needed = rows * 3
    sources = select_unique_page_sources(needed, rng, files)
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
        if len(sources) >= 2 and idx1 == idx0:
            idx1 = (idx0 + 1) % len(sources)

        a = sources[idx0]
        b = sources[idx1]
        seq = [a, b, a, b, a] if (i % 2 == 0) else [a, a, b, a, a]

        bw = min(68.0, rh * 0.95)
        bh = rh - 14.0
        ans_x = x + w - bw - 10
        ans_y = ry + 7.0
        draw_box(c, ans_x, ans_y, bw, bh, accent, "Next")

        slots = len(seq)
        seq_w = (ans_x - 16) - (x + 10)
        slot_w = (seq_w - 6 * (slots - 1)) / slots
        for s_idx, (sk, sp) in enumerate(seq):
            sx = x + 10 + s_idx * (slot_w + 6)
            draw_animal_image(c, sk, sp, sx, ry + 7, slot_w, rh - 14)

        c.restoreState()


def render_picture_value_page(
    c: canvas.Canvas,
    x: float,
    top_y: float,
    w: float,
    h: float,
    rng: random.Random,
    files: list[Path],
    spec: PageSpec,
):
    accent = colors.HexColor(spec.accent_hex)
    tint = colors.HexColor(spec.tint_hex)

    legend_h = 84.0
    legend_y = top_y - legend_h
    sources = select_unique_page_sources(5, rng, files)
    vals = rng.sample(range(1, 6), 3)
    legend_items = list(zip(sources[:3], vals))

    c.saveState()
    c.setStrokeColor(accent)
    c.setFillColor(tint)
    c.setLineWidth(1.3)
    c.roundRect(x, legend_y, w, legend_h, radius=8, stroke=1, fill=1)
    c.setFillColor(accent)
    c.setFont("Helvetica-Bold", 10)
    c.drawString(x + 10, legend_y + legend_h - 14, "Animal Value Key:")

    col_w = w / 3.0
    for idx, ((k, p), v) in enumerate(legend_items):
        lx = x + idx * col_w + 10
        draw_animal_image(c, k, p, lx, legend_y + 8, 42, 46)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica-Bold", 14)
        c.drawString(lx + 48, legend_y + 24, f"= {v}")
    c.restoreState()

    grid_top = legend_y - 10.0
    grid_h = grid_top - (top_y - h)
    rows = 3
    cols = 2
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

        bw, bh = 52.0, 32.0
        bx = cx + cw - bw - 10
        by = cy + (ch - bh) / 2.0
        draw_box(c, bx, by, bw, bh, accent, "Value")

        eq_w = (bx - 12) - (cx + 10)
        item_w = (eq_w - 36) / 2.0
        draw_animal_image(c, k1, p1, cx + 10, cy + 12, item_w, ch - 24)
        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 16)
        c.drawCentredString(cx + 10 + item_w + 9, cy + ch / 2.0 - 5, "+" if is_add else "-")
        draw_animal_image(c, k2, p2, cx + 10 + item_w + 18, cy + 12, item_w, ch - 24)
        c.drawCentredString(bx - 10, cy + ch / 2.0 - 5, "=")
        c.restoreState()


def render_page_body(
    c: canvas.Canvas,
    x: float,
    top_y: float,
    w: float,
    h: float,
    rng: random.Random,
    files: list[Path],
    spec: PageSpec,
):
    if spec.topic == "counting":
        render_counting_page(c, x, top_y, w, h, rng, files, spec)
    elif spec.topic == "comparing":
        render_comparing_page(c, x, top_y, w, h, rng, files, spec)
    elif spec.topic == "matching":
        render_matching_page(c, x, top_y, w, h, rng, files, spec)
    elif spec.topic == "greater_less":
        render_greater_less_page(c, x, top_y, w, h, rng, files, spec)
    elif spec.topic == "addition":
        render_addition_page(c, x, top_y, w, h, rng, files, spec)
    elif spec.topic == "subtraction":
        render_subtraction_page(c, x, top_y, w, h, rng, files, spec)
    elif spec.topic == "pattern":
        render_pattern_page(c, x, top_y, w, h, rng, files, spec)
    else:
        render_picture_value_page(c, x, top_y, w, h, rng, files, spec)


# ==============================================================================
# 6. Main Generator Entrypoint
# ==============================================================================
def generate_25_page_worksheet(
    output_path: Path | str = DEFAULT_OUTPUT_PDF,
    seed: int = 2026,
    extra_image_dirs: list[Path | str] | None = None,
    custom_font_path: Path | str | None = None,
) -> Path:
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)

    font_name = register_display_font(custom_font_path=custom_font_path)
    rng = random.Random(seed)
    color_files = scan_color_animal_files(extra_image_dirs=extra_image_dirs)
    specs = build_25_page_specs()

    page_w, page_h = A4
    margin_x = 26.0
    margin_top = 24.0
    margin_bottom = 26.0
    content_w = page_w - 2 * margin_x

    c = canvas.Canvas(str(out_file), pagesize=A4)
    c.setTitle("Math Worksheets - 25 Pages")

    for spec in specs:
        draw_unique_page_frame(c, page_w, page_h, spec)

        badge_sources = select_unique_page_sources(1, rng, color_files)
        badge_key, badge_path = badge_sources[0]

        header_h = 62.0
        cur_y = draw_unique_header(c, font_name, margin_x, page_h - margin_top, content_w, header_h, spec)

        inst_h = 26.0
        cur_y = draw_unique_instruction(c, margin_x, cur_y - 6.0, content_w, inst_h, spec, badge_key, badge_path)

        body_top = cur_y - 8.0
        body_h = body_top - margin_bottom
        render_page_body(c, margin_x, body_top, content_w, body_h, rng, color_files, spec)

        c.saveState()
        c.setFillColor(colors.HexColor("#64748B"))
        c.setFont("Helvetica", 8.5)
        c.drawCentredString(page_w / 2.0, 16.0, f"Page {spec.page_num} of 25")
        c.restoreState()

        c.showPage()

    c.save()
    return out_file


if __name__ == "__main__":
    created = generate_25_page_worksheet()
    print(f"Generated 25-page worksheet: {created}")
