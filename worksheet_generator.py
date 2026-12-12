from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ANIMALS_COLOR_DIRS = [
    APP_DIR / "assets" / "animals" / "color",
    Path("/sdcard/worksheet_factory/assets/animals/color"),
]


def scan_color_animal_files() -> list[Path]:
    seen_resolved: set[Path] = set()
    files: list[Path] = []
    for folder in ANIMALS_COLOR_DIRS:
        if not folder.exists():
            continue
        for p in sorted(folder.rglob("*"), key=lambda x: x.name.lower()):
            if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS:
                rp = p.resolve()
                if rp not in seen_resolved:
                    seen_resolved.add(rp)
                    files.append(p)
    return files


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

    # ป้องกัน IndexError หากจำนวนรูปที่มีจริงน้อยกว่า needed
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

        if i % 2 == 0:
            seq = [a, b, a, b, a]
        else:
            seq = [a, a, b, a, a]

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
