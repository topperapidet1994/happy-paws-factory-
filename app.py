import base64
import copy
import hashlib
import inspect
import io
import json
import math
import os
import random
import re
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import streamlit as st
from PIL import Image, ImageDraw, ImageFont

st.set_page_config(
    page_title="Happy Paws Learning — Worksheet Studio",
    page_icon="🐾",
    layout="wide",
)

import worksheet_generator as wg
from gemini_studio_qa import (
    LATEST_GEMINI_MODEL,
    CoverDesignPlan,
    ListingDesignPlan,
    generate_creative_math_pack_with_gemini,
    generate_gemini_cover_and_listing,
    test_and_cache_gemini_connection,
    verify_worksheet_packet,
)

try:
    from google import genai
    from google.genai import types as genai_types
except Exception:
    genai = None
    genai_types = None

try:
    import fitz  # PyMuPDF
except Exception:
    fitz = None

try:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas as rl_canvas
except Exception:
    letter = None
    rl_canvas = None

try:
    APP_ROOT = Path(__file__).resolve().parent
except NameError:
    APP_ROOT = Path.cwd()


def _wg(name: str, fallback=None):
    return getattr(wg, name, fallback)


@dataclass
class _FallbackPage:
    page_num: int = 1
    topic: str = "t_add"
    format_kind: str = "add_row"
    title: str = "US Math Worksheet"
    instruction: str = "Solve each problem carefully."
    layout_id: int = 0
    accent_hex: str = "#1E3A8A"
    tint_hex: str = "#EFF6FF"
    badge_src: tuple[str, str | None] = ("cat", None)
    items: list[dict] = field(default_factory=list)
    extra: dict = field(default_factory=dict)


@dataclass
class _FallbackConfig:
    grade_level: str = "Kindergarten (Ages 5-6)"
    subject: str = "Math"
    topic_choice: str = "ALL_IN_GRADE"
    custom_topic: str = ""
    difficulty: str = "Medium"
    selected_topics: list[str] = field(default_factory=list)
    selected_categories: list[str] = field(default_factory=list)
    total_pages: int = 25
    seed: int = 2026
    variant_offset: int = 0
    topic_order_mode: str = "Varied Every Page"
    include_answer_key: bool = True
    frame_style: str = "Auto (Varied)"
    font_choice: str = "Auto (Default)"


GRADE_LEVELS = _wg(
    "GRADE_LEVELS",
    {
        "Pre-K (Ages 3-4)": {"min_n": 1, "max_n": 5, "max_add": 5, "grade_tag": "Pre-K"},
        "Kindergarten (Ages 5-6)": {"min_n": 1, "max_n": 10, "max_add": 10, "grade_tag": "Kindergarten"},
        "Grade 1 (Ages 6-7)": {"min_n": 1, "max_n": 20, "max_add": 20, "grade_tag": "Grade 1"},
        "Grade 2 (Ages 7-8)": {"min_n": 2, "max_n": 50, "max_add": 50, "grade_tag": "Grade 2"},
        "Grade 3 (Ages 8-9)": {"min_n": 5, "max_n": 100, "max_add": 100, "grade_tag": "Grade 3"},
    },
)
DIFFICULTY_PROFILES = _wg(
    "DIFFICULTY_PROFILES",
    {
        "Easy": {"label": "Easy", "scale": 0.65, "rows_boost": -1},
        "Medium": {"label": "Medium", "scale": 0.90, "rows_boost": 0},
        "Challenge": {"label": "Challenge", "scale": 1.0, "rows_boost": 1},
    },
)
FRAME_OPTIONS = _wg(
    "FRAME_OPTIONS",
    {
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
    },
)
WorksheetConfig = _wg("WorksheetConfig", _FallbackConfig)


def _generate_fresh_seed() -> int:
    return random.SystemRandom().randint(100000, 9999999)


def _topic_cycle_key(
    grade_level: str,
    topic_choice: str,
    custom_topic: str,
    selected_topics: list[str] | tuple[str, ...],
) -> tuple:
    return (
        str(grade_level),
        str(topic_choice),
        str(custom_topic or "").strip().lower(),
        tuple(selected_topics or ()),
    )


def _get_variant_offset(cycle_key: tuple) -> int:
    offsets = st.session_state.setdefault("topic_variant_offsets", {})
    return int(offsets.get(cycle_key, 0))


def _advance_variant_offset(cycle_key: tuple, step: int = 1) -> int:
    offsets = st.session_state.setdefault("topic_variant_offsets", {})
    cur = int(offsets.get(cycle_key, 0))
    nxt = cur + max(1, int(step))
    offsets[cycle_key] = nxt
    return nxt


def _fallback_get_topics_for_grade(grade_level: str) -> dict[str, tuple[str, str, str]]:
    grade_topics = _wg("GRADE_TOPICS", {})
    if isinstance(grade_topics, dict) and grade_level in grade_topics:
        return dict(grade_topics[grade_level])
    return {
        "t_add": ("Add Within 10", "Solve each addition problem.", "add_row"),
        "t_sub": ("Subtract Within 10", "Solve each subtraction problem.", "sub_row"),
    }


def _fallback_discover_fonts(extra_font_path=None) -> dict[str, str]:
    out: dict[str, str] = {}
    if extra_font_path and Path(extra_font_path).exists():
        p = Path(extra_font_path)
        out[f"✨ {p.stem}"] = str(p)
    return out


def _fallback_scan_images(extra_category_dirs=None) -> dict[str, list[Path]]:
    cats: dict[str, list[Path]] = {}
    if extra_category_dirs:
        for cat_name, folder in extra_category_dirs.items():
            fp = Path(folder)
            if fp.exists() and fp.is_dir():
                imgs = [p for p in sorted(fp.rglob("*")) if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}]
                if imgs:
                    cats[cat_name] = imgs
    return cats


def _fallback_listing_kit(cfg, pages):
    g_tag = GRADE_LEVELS.get(cfg.grade_level, {}).get("grade_tag", cfg.grade_level)
    custom_t = str(getattr(cfg, "custom_topic", "") or "").strip()
    topic_part = f" - {custom_t}" if getattr(cfg, "topic_choice", "") == "CUSTOM_TOPIC" and custom_t else ""
    return {
        "title": f"{g_tag} Math{topic_part} Worksheets ({len(pages)} Pages)",
        "tags": "no prep printable, math worksheets, elementary math, answer key included",
        "description": f"No-prep {g_tag} Math practice packet with {len(pages)} worksheet pages.",
    }


def _fallback_zip(full_pdf, preview_pdf, cover_png, preview_pngs, listing_dict, seed_val):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"worksheets_seed_{seed_val}.pdf", full_pdf or b"")
        zf.writestr("tpt_preview_4_pages.pdf", preview_pdf or b"")
        zf.writestr("cover_1x1_square.png", cover_png or b"")
        for p_num, png_b in preview_pngs or []:
            zf.writestr(f"tpt_preview_page_{p_num}.png", png_b)
        zf.writestr("tpt_listing.json", json.dumps(listing_dict, ensure_ascii=False, indent=2))
    return buf.getvalue()


get_topics_for_grade = _wg("get_topics_for_grade", _fallback_get_topics_for_grade)
discover_available_fonts = _wg("discover_available_fonts", _fallback_discover_fonts)
scan_categorized_images = _wg("scan_categorized_images", _fallback_scan_images)
rebind_page_to_categories = _wg("rebind_page_to_categories")
_wg_apply_real_patch = _wg("apply_real_patch_to_pages")
build_tpt_listing_kit = _wg("build_tpt_listing_kit", _fallback_listing_kit)
build_zip_bundle = _wg("build_zip_bundle", _fallback_zip)
_wg_generate_packet_data = _wg("generate_packet_data")
_wg_deduplicate_packet = _wg("deduplicate_packet_items")
_wg_item_signature = _wg("_item_signature")
_wg_render_pdf_from_pages = _wg("render_pdf_from_pages")
select_4_preview_pages = _wg("select_4_preview_pages", lambda pages: [1, 2, 3, 4][: len(pages)])


def apply_real_patch_to_pages(pages, p_target, i_target, act_choice, txt_in, n1_in, n2_in, cfg, categories_map):
    if callable(_wg_apply_real_patch):
        return _wg_apply_real_patch(pages, p_target, i_target, act_choice, txt_in, n1_in, n2_in, cfg, categories_map)
    return pages, "ไม่มีฟังก์ชันแก้ข้อมูล"


def generate_packet_data(cfg, categories_map):
    v_off = int(getattr(cfg, "variant_offset", 0) or 0)
    if callable(_wg_generate_packet_data):
        sig_params = inspect.signature(_wg_generate_packet_data).parameters
        if "variant_offset" in sig_params:
            return _wg_generate_packet_data(cfg, categories_map, variant_offset=v_off)
        return _wg_generate_packet_data(cfg, categories_map)
    return []


def render_pdf_from_pages(pages, cfg, custom_font_path=None, page_subset=None, include_answer_key=True):
    if callable(_wg_render_pdf_from_pages):
        return _wg_render_pdf_from_pages(
            pages,
            cfg,
            custom_font_path=custom_font_path,
            page_subset=page_subset,
            include_answer_key=include_answer_key,
        )
    if rl_canvas and letter:
        buf = io.BytesIO()
        c = rl_canvas.Canvas(buf, pagesize=letter)
        c.drawString(50, 700, "Worksheet Packet")
        c.save()
        return buf.getvalue()
    return b""


STUDIO_DATA_DIR = APP_ROOT / ".studio_data"
STUDIO_DATA_DIR.mkdir(parents=True, exist_ok=True)

UPLOAD_TEMP_DIR = STUDIO_DATA_DIR / "uploads"
UPLOAD_TEMP_DIR.mkdir(parents=True, exist_ok=True)

PERSISTENT_CAT_ROOT = STUDIO_DATA_DIR / "categories"
PERSISTENT_CAT_ROOT.mkdir(parents=True, exist_ok=True)
PERSISTENT_CAT_META_FILE = PERSISTENT_CAT_ROOT / "categories_meta.json"

PERSISTENT_LOGO_DIR = STUDIO_DATA_DIR / "logo"
PERSISTENT_LOGO_DIR.mkdir(parents=True, exist_ok=True)
PERSISTENT_LOGO_FILE = PERSISTENT_LOGO_DIR / "active_logo.png"

FONT_CACHE_DIR = STUDIO_DATA_DIR / "tpt_fonts"
FONT_CACHE_DIR.mkdir(parents=True, exist_ok=True)

PERSIST_STATE_FILE = STUDIO_DATA_DIR / "persisted_session.json"

DEFAULT_LOGO_CANDIDATES = [
    APP_ROOT / "31154102_2.jpg",
    APP_ROOT / "31154102.jpg",
    APP_ROOT / "assets/31154102_2.jpg",
    APP_ROOT / "assets/31154102.jpg",
    APP_ROOT / "assets/happy_paws_logo.png",
    APP_ROOT / "assets/logo.png",
    APP_ROOT / "logo.png",
]

TPT_15_FONTS: list[tuple[str, str]] = [
    ("✨ Fredoka (TpT Cute Rounded)", "Fredoka:wght@700"),
    ("✨ Baloo 2 (TpT Playful Kids)", "Baloo+2:wght@700"),
    ("✨ Nunito (TpT Friendly Clean)", "Nunito:wght@800"),
    ("✨ Quicksand (TpT Soft Modern)", "Quicksand:wght@700"),
    ("✨ Patrick Hand (TpT Handwriting)", "Patrick+Hand"),
    ("✨ Comfortaa (TpT Bubble Round)", "Comfortaa:wght@700"),
    ("✨ Indie Flower (TpT Sketchy Fun)", "Indie+Flower"),
    ("✨ Caveat (TpT Marker Note)", "Caveat:wght@700"),
    ("✨ Chewy (TpT Bold Cartoon)", "Chewy"),
    ("✨ Gloria Hallelujah (TpT Classroom)", "Gloria+Hallelujah"),
    ("✨ Bubblegum Sans (TpT Comic Fun)", "Bubblegum+Sans"),
    ("✨ Shadows Into Light (TpT Neat Print)", "Shadows+Into+Light"),
    ("✨ Luckiest Guy (TpT Bold Display)", "Luckiest+Guy"),
    ("✨ Comic Neue (TpT Friendly Bold)", "Comic+Neue:wght@700"),
    ("✨ Sour Gummy (TpT Sweet Primary)", "Sour+Gummy:wght@700"),
]


def _load_persisted_state() -> dict:
    mem = st.session_state.get("_mem_persisted_state")
    if isinstance(mem, dict) and mem:
        return dict(mem)
    try:
        if PERSIST_STATE_FILE.exists():
            data = json.loads(PERSIST_STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                st.session_state["_mem_persisted_state"] = dict(data)
                return data
    except Exception:
        pass
    return {}


def _save_persisted_state(updates: dict):
    cur = _load_persisted_state()
    cur.update(updates)
    st.session_state["_mem_persisted_state"] = dict(cur)
    try:
        STUDIO_DATA_DIR.mkdir(parents=True, exist_ok=True)
        PERSIST_STATE_FILE.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _save_persistent_logo_bytes(raw_bytes: bytes) -> bool:
    try:
        with Image.open(io.BytesIO(raw_bytes)) as im:
            im.verify()
        b_copy = bytes(raw_bytes)
        st.session_state["_mem_logo_bytes"] = b_copy
        PERSISTENT_LOGO_DIR.mkdir(parents=True, exist_ok=True)
        PERSISTENT_LOGO_FILE.write_bytes(b_copy)
        _save_persisted_state({
            "logo_removed": False,
            "logo_b64": base64.b64encode(b_copy).decode("ascii"),
        })
        return True
    except Exception:
        return False


def _clear_persistent_logo():
    st.session_state["_mem_logo_bytes"] = None
    try:
        if PERSISTENT_LOGO_FILE.exists():
            PERSISTENT_LOGO_FILE.unlink()
    except Exception:
        pass
    _save_persisted_state({
        "logo_removed": True,
        "logo_b64": "",
    })


def _load_persistent_logo_bytes() -> bytes | None:
    persisted = _load_persisted_state()
    if persisted.get("logo_removed") is True:
        return None

    mem_logo = st.session_state.get("_mem_logo_bytes")
    if isinstance(mem_logo, (bytes, bytearray)) and len(mem_logo) > 100:
        return bytes(mem_logo)

    try:
        if PERSISTENT_LOGO_FILE.exists() and PERSISTENT_LOGO_FILE.stat().st_size > 100:
            data = PERSISTENT_LOGO_FILE.read_bytes()
            st.session_state["_mem_logo_bytes"] = data
            return data
    except Exception:
        pass

    b64_str = str(persisted.get("logo_b64") or "").strip()
    if b64_str:
        try:
            decoded = base64.b64decode(b64_str.encode("ascii"))
            if len(decoded) > 100:
                st.session_state["_mem_logo_bytes"] = decoded
                PERSISTENT_LOGO_DIR.mkdir(parents=True, exist_ok=True)
                PERSISTENT_LOGO_FILE.write_bytes(decoded)
                return decoded
        except Exception:
            pass

    for cand in DEFAULT_LOGO_CANDIDATES:
        try:
            if cand.exists() and cand.is_file():
                data = cand.read_bytes()
                if len(data) > 100:
                    _save_persistent_logo_bytes(data)
                    return data
        except Exception:
            continue

    return None


def _load_persistent_categories_meta() -> dict[str, str]:
    out: dict[str, str] = {}
    mem_meta = st.session_state.get("_mem_cats_meta")
    if isinstance(mem_meta, dict):
        for k, v in mem_meta.items():
            dp = Path(str(v))
            dp.mkdir(parents=True, exist_ok=True)
            out[str(k)] = str(dp)
    try:
        if PERSISTENT_CAT_META_FILE.exists():
            raw = json.loads(PERSISTENT_CAT_META_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for cname, dpath in raw.items():
                    dp = Path(str(dpath))
                    dp.mkdir(parents=True, exist_ok=True)
                    out[str(cname)] = str(dp)
    except Exception:
        pass
    if PERSISTENT_CAT_ROOT.exists():
        for sub in sorted(PERSISTENT_CAT_ROOT.iterdir()):
            if sub.is_dir() and sub.name.startswith("cat_"):
                cname = sub.name[4:].replace("_", " ").strip() or sub.name
                if cname not in out:
                    out[cname] = str(sub)
    st.session_state["_mem_cats_meta"] = dict(out)
    return out


def _save_persistent_categories_meta(cat_map: dict[str, str]):
    st.session_state["_mem_cats_meta"] = dict(cat_map)
    try:
        PERSISTENT_CAT_ROOT.mkdir(parents=True, exist_ok=True)
        PERSISTENT_CAT_META_FILE.write_text(json.dumps(cat_map, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _create_persistent_category(cat_name: str) -> tuple[bool, str]:
    clean_name = re.sub(r"\s+", " ", (cat_name or "").strip())
    if not clean_name:
        return False, "กรุณาพิมพ์ชื่อหมวดหมู่ก่อนกดเพิ่ม"
    meta = _load_persistent_categories_meta()
    if clean_name in meta:
        return True, f"มีหมวดหมู่ '{clean_name}' อยู่แล้ว เลือกอัปโหลดรูปได้เลย"
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", clean_name).strip("_") or "custom"
    folder = PERSISTENT_CAT_ROOT / f"cat_{slug}"
    folder.mkdir(parents=True, exist_ok=True)
    meta[clean_name] = str(folder)
    _save_persistent_categories_meta(meta)
    wg.clear_generator_caches()
    return True, f"เพิ่มหมวดหมู่ '{clean_name}' เรียบร้อยแล้ว"


def _save_files_to_persistent_category(uploaded_files, cat_name: str) -> int:
    if not uploaded_files or not cat_name:
        return 0
    meta = _load_persistent_categories_meta()
    if cat_name not in meta:
        _create_persistent_category(cat_name)
        meta = _load_persistent_categories_meta()
    target_dir = Path(meta[cat_name])
    target_dir.mkdir(parents=True, exist_ok=True)
    saved_n = 0
    for uf in uploaded_files:
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", uf.name)
        dest = target_dir / safe_name
        dest.write_bytes(uf.getvalue())
        saved_n += 1
    if saved_n > 0:
        wg.clear_generator_caches()
    return saved_n


def _load_bold_font(font_path: Path | None, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = []
    if font_path and Path(font_path).exists():
        candidates.append(str(font_path))
    for sys_p in [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ]:
        if Path(sys_p).exists():
            candidates.append(sys_p)

    for fp in candidates:
        try:
            return ImageFont.truetype(fp, size=max(16, int(size)))
        except Exception:
            continue
    return ImageFont.load_default()


def _draw_outlined_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[int, int],
    text: str,
    font,
    fill=(255, 255, 255),
    stroke_fill=(24, 48, 92),
    stroke_width: int = 5,
):
    x, y = xy
    if stroke_width > 0:
        for dx in range(-stroke_width, stroke_width + 1):
            for dy in range(-stroke_width, stroke_width + 1):
                if dx == 0 and dy == 0:
                    continue
                if dx * dx + dy * dy <= stroke_width * stroke_width + 1:
                    draw.text((x + dx, y + dy), text, font=font, fill=stroke_fill)
    draw.text((x, y), text, font=font, fill=fill)


def _paste_circular_logo(
    canvas: Image.Image,
    logo_bytes: bytes | None,
    cx: int,
    cy: int,
    diameter: int = 98,
    border_rgb: tuple[int, int, int] = (20, 46, 96),
) -> bool:
    if not isinstance(logo_bytes, (bytes, bytearray)) or len(logo_bytes) <= 100:
        return False
    try:
        with Image.open(io.BytesIO(bytes(logo_bytes))) as im:
            rgba = im.convert("RGBA")
        iw, ih = rgba.size
        side = min(iw, ih)
        left = (iw - side) // 2
        top = (ih - side) // 2
        sq = rgba.crop((left, top, left + side, top + side)).resize(
            (diameter, diameter), Image.Resampling.LANCZOS
        )

        mask = Image.new("L", (diameter, diameter), 0)
        mdraw = ImageDraw.Draw(mask)
        mdraw.ellipse([0, 0, diameter - 1, diameter - 1], fill=255)

        badge_bg = Image.new("RGBA", (diameter, diameter), (255, 255, 255, 255))
        badge_bg.paste(sq, (0, 0), sq)
        badge_bg.putalpha(mask)

        x0 = cx - diameter // 2
        y0 = cy - diameter // 2

        shadow_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(shadow_layer)
        sdraw.ellipse([x0 - 4, y0 + 2, x0 + diameter + 4, y0 + diameter + 8], fill=(15, 23, 42, 55))
        sdraw.ellipse(
            [x0 - 5, y0 - 5, x0 + diameter + 5, y0 + diameter + 5],
            fill=(255, 255, 255, 255),
            outline=(*border_rgb, 255),
            width=5,
        )
        canvas.alpha_composite(shadow_layer)
        canvas.alpha_composite(badge_bg, (x0, y0))
        return True
    except Exception:
        return False


def _render_bold_tpt_cover_png(
    cover_plan: CoverDesignPlan,
    preview_pngs: list[tuple[int, bytes]],
    font_path: Path | None = None,
    total_pages_count: int = 25,
    headline_scale: float = 1.15,
    subheadline_scale: float = 1.1,
    size_px: int = 1200,
    logo_bytes: bytes | None = None,
) -> bytes:
    w = h = int(size_px)
    canvas = Image.new("RGBA", (w, h), (222, 245, 255, 255))
    draw = ImageDraw.Draw(canvas)

    top_c = getattr(cover_plan, "bg_top_rgb", None) or (214, 243, 255)
    bot_c = getattr(cover_plan, "bg_bot_rgb", None) or (255, 246, 224)
    acc_c = getattr(cover_plan, "accent_rgb", None) or (20, 110, 150)

    for y in range(h):
        t = y / max(1, h - 1)
        r = int(top_c[0] * (1 - t) + bot_c[0] * t)
        g = int(top_c[1] * (1 - t) + bot_c[1] * t)
        b = int(top_c[2] * (1 - t) + bot_c[2] * t)
        draw.line([(0, y), (w, y)], fill=(r, g, b, 255))

    pad = 32
    draw.rounded_rectangle(
        [pad, pad, w - pad, h - pad],
        radius=46,
        fill=(255, 255, 255, 228),
        outline=(*acc_c, 255),
        width=10,
    )

    h1_size = int(84 * headline_scale)
    h2_size = int(38 * subheadline_scale)
    font_h1 = _load_bold_font(font_path, h1_size)
    font_h2 = _load_bold_font(font_path, h2_size)
    font_noprep = _load_bold_font(font_path, 38)
    font_pages = _load_bold_font(font_path, 42)
    font_brand = _load_bold_font(font_path, 44)

    headline_txt = str(getattr(cover_plan, "headline", "KINDERGARTEN MATH") or "KINDERGARTEN MATH").upper()
    sub_txt = str(getattr(cover_plan, "subheadline", "US Curriculum • Medium") or "US Curriculum • Medium")
    noprep_txt = str(getattr(cover_plan, "badge_text", "NO PREP PRINTABLE") or "NO PREP PRINTABLE").upper()
    pages_txt = f"{int(total_pages_count)} PAGES"
    brand_txt = "Happy Paws Learning"

    while getattr(font_h1, "size", h1_size) > 46:
        bbox = draw.textbbox((0, 0), headline_txt, font=font_h1)
        if (bbox[2] - bbox[0]) <= (w - 150):
            break
        font_h1 = _load_bold_font(font_path, int(getattr(font_h1, "size", h1_size) * 0.9))

    h1_x, h1_y = 70, 50
    _draw_outlined_text(
        draw,
        (h1_x, h1_y),
        headline_txt,
        font=font_h1,
        fill=(255, 214, 46, 255),
        stroke_fill=(20, 46, 96, 255),
        stroke_width=7,
    )
    h1_box = draw.textbbox((h1_x, h1_y), headline_txt, font=font_h1)

    h2_x = 74
    h2_y = int(h1_box[3]) + 16
    _draw_outlined_text(
        draw,
        (h2_x, h2_y),
        sub_txt,
        font=font_h2,
        fill=(255, 255, 255, 255),
        stroke_fill=(30, 68, 122, 255),
        stroke_width=5,
    )
    h2_box = draw.textbbox((h2_x, h2_y), sub_txt, font=font_h2)

    bar_y0 = max(225, int(h2_box[3]) + 16)
    bar_y1 = bar_y0 + 70
    draw.rounded_rectangle(
        [70, bar_y0, 742, bar_y1],
        radius=18,
        fill=(255, 86, 86, 255),
        outline=(255, 255, 255, 255),
        width=5,
    )
    nb = draw.textbbox((0, 0), noprep_txt, font=font_noprep)
    draw.text(
        (70 + (742 - 70 - (nb[2] - nb[0])) // 2, bar_y0 + (bar_y1 - bar_y0 - (nb[3] - nb[1])) // 2 - 3),
        noprep_txt,
        font=font_noprep,
        fill=(255, 255, 255, 255),
    )

    draw.rounded_rectangle(
        [764, bar_y0, w - 70, bar_y1],
        radius=18,
        fill=(22, 163, 74, 255),
        outline=(255, 255, 255, 255),
        width=5,
    )
    pb = draw.textbbox((0, 0), pages_txt, font=font_pages)
    draw.text(
        (764 + ((w - 70) - 764 - (pb[2] - pb[0])) // 2, bar_y0 + (bar_y1 - bar_y0 - (pb[3] - pb[1])) // 2 - 4),
        pages_txt,
        font=font_pages,
        fill=(255, 255, 255, 255),
    )

    footer_x0 = 185
    footer_x1 = w - 185
    footer_y0 = 1024
    footer_y1 = 1144
    footer_w = footer_x1 - footer_x0
    footer_h = footer_y1 - footer_y0

    draw.rounded_rectangle(
        [footer_x0, footer_y0, footer_x1, footer_y1],
        radius=26,
        fill=(255, 252, 240, 248),
        outline=(20, 46, 96, 255),
        width=5,
    )

    logo_diam = 88
    gap_between = 20
    has_raw_logo = isinstance(logo_bytes, (bytes, bytearray)) and len(logo_bytes) > 100

    max_text_w = (footer_w - 60 - (logo_diam + gap_between)) if has_raw_logo else (footer_w - 60)
    while getattr(font_brand, "size", 44) > 26:
        bb = draw.textbbox((0, 0), brand_txt, font=font_brand)
        if (bb[2] - bb[0]) <= max_text_w:
            break
        font_brand = _load_bold_font(font_path, int(getattr(font_brand, "size", 44) * 0.92))

    bb = draw.textbbox((0, 0), brand_txt, font=font_brand)
    brand_w = bb[2] - bb[0]
    brand_h = bb[3] - bb[1]

    if has_raw_logo:
        group_w = brand_w + gap_between + logo_diam
        group_start_x = footer_x0 + (footer_w - group_w) // 2
        brand_x = group_start_x
        brand_y = footer_y0 + (footer_h - brand_h) // 2 - 3
        _draw_outlined_text(
            draw,
            (brand_x, brand_y),
            brand_txt,
            font=font_brand,
            fill=(20, 46, 96, 255),
            stroke_fill=(255, 255, 255, 255),
            stroke_width=4,
        )
        logo_cx = group_start_x + brand_w + gap_between + (logo_diam // 2)
        logo_cy = footer_y0 + footer_h // 2
        _paste_circular_logo(canvas, logo_bytes, cx=logo_cx, cy=logo_cy, diameter=logo_diam)
    else:
        brand_x = footer_x0 + (footer_w - brand_w) // 2
        brand_y = footer_y0 + (footer_h - brand_h) // 2 - 3
        _draw_outlined_text(
            draw,
            (brand_x, brand_y),
            brand_txt,
            font=font_brand,
            fill=(20, 46, 96, 255),
            stroke_fill=(255, 255, 255, 255),
            stroke_width=4,
        )

    letter_ratio = 8.5 / 11.0
    back_h = max(560, min(610, (footer_y0 - 22) - (bar_y1 + 40)))
    back_w = int(back_h * letter_ratio)
    back_y0 = bar_y1 + 36
    back_y1 = back_y0 + back_h

    back_slots = [
        (74, back_y0, 74 + back_w, back_y1, "PAGE 1", 5),
        (w - 74 - back_w, back_y0, w - 74, back_y1, "PAGE 2", 5),
    ]

    for idx, (x0, y0, x1, y1, fallback_lbl, bw) in enumerate(back_slots):
        draw.rounded_rectangle(
            [x0 - 5, y0 + 5, x1 + 5, y1 + 5],
            radius=18,
            fill=(15, 23, 42, 45),
        )
        draw.rounded_rectangle(
            [x0, y0, x1, y1],
            radius=16,
            fill=(255, 255, 255, 255),
            outline=(51, 85, 135, 255),
            width=bw,
        )
        placed = False
        if idx < len(preview_pngs):
            try:
                p_im = Image.open(io.BytesIO(preview_pngs[idx][1])).convert("RGBA")
                target_box = p_im.resize((x1 - x0 - 12, y1 - y0 - 12), Image.Resampling.LANCZOS)
                canvas.alpha_composite(target_box, (x0 + 6, y0 + 6))
                placed = True
            except Exception:
                placed = False

        if not placed:
            f_s = _load_bold_font(font_path, 34)
            sb = draw.textbbox((0, 0), fallback_lbl, font=f_s)
            draw.text(
                (x0 + ((x1 - x0) - (sb[2] - sb[0])) // 2, y0 + ((y1 - y0) - (sb[3] - sb[1])) // 2),
                fallback_lbl,
                font=f_s,
                fill=(51, 85, 135, 255),
            )

    hero_h = back_h + 24
    hero_w = int(hero_h * letter_ratio)
    hero_x0 = (w - hero_w) // 2
    hero_x1 = hero_x0 + hero_w
    hero_y0 = back_y0 - 22
    hero_y1 = hero_y0 + hero_h

    draw.rounded_rectangle(
        [hero_x0 - 8, hero_y0 + 10, hero_x1 + 8, hero_y1 + 12],
        radius=22,
        fill=(15, 23, 42, 85),
    )
    draw.rounded_rectangle(
        [hero_x0 - 6, hero_y0 - 6, hero_x1 + 6, hero_y1 + 6],
        radius=20,
        fill=(255, 214, 46, 255),
        outline=(20, 46, 96, 255),
        width=7,
    )

    hero_placed = False
    if len(preview_pngs) >= 3:
        try:
            h_im = Image.open(io.BytesIO(preview_pngs[2][1])).convert("RGBA")
            h_box = h_im.resize((hero_w - 14, hero_h - 14), Image.Resampling.LANCZOS)
            canvas.alpha_composite(h_box, (hero_x0 + 7, hero_y0 + 7))
            hero_placed = True
        except Exception:
            hero_placed = False

    if not hero_placed:
        f_h = _load_bold_font(font_path, 42)
        hb = draw.textbbox((0, 0), "PAGE 3", font=f_h)
        draw.text(
            (hero_x0 + (hero_w - (hb[2] - hb[0])) // 2, hero_y0 + (hero_h - (hb[3] - hb[1])) // 2),
            "PAGE 3",
            font=f_h,
            fill=(20, 46, 96, 255),
        )

    out_buf = io.BytesIO()
    canvas.convert("RGB").save(out_buf, format="PNG")
    return out_buf.getvalue()


def _generate_real_ai_cover_image(
    cfg,
    cover_plan: CoverDesignPlan,
    api_key: str,
    model_name: str,
    custom_prompt: str = "",
    mascot_img_bytes: bytes | None = None,
    font_path: Path | None = None,
    logo_bytes: bytes | None = None,
) -> tuple[bytes | None, str]:
    local_plan = copy.deepcopy(cover_plan)
    if custom_prompt and custom_prompt.strip():
        local_plan.subheadline = custom_prompt.strip()[:48]
    local_plan.source = "Gemini Free Mode (3-Sheet + Happy Paws Learning)"

    preview_list: list[tuple[int, bytes]] = []
    cur_art = st.session_state.get("std_artifacts")
    if isinstance(cur_art, dict) and cur_art.get("preview_pngs"):
        preview_list = list(cur_art["preview_pngs"])[:3]

    pages_now = st.session_state.get("std_pages_data") or []
    pages_cnt = len(pages_now) if pages_now else int(getattr(cfg, "total_pages", 25))
    effective_logo = logo_bytes if logo_bytes is not None else mascot_img_bytes

    rendered_png = _render_bold_tpt_cover_png(
        cover_plan=local_plan,
        preview_pngs=preview_list,
        font_path=font_path,
        total_pages_count=pages_cnt,
        headline_scale=float(st.session_state.get("cover_headline_scale", 1.15)),
        subheadline_scale=float(st.session_state.get("cover_subheadline_scale", 1.1)),
        size_px=1200,
        logo_bytes=effective_logo,
    )
    return rendered_png, f"สร้างภาพปก 1:1 สำเร็จ (Happy Paws Learning + โลโก้มุมล่างขวา • {pages_cnt} PAGES)"


def _ensure_valid_image_bytes(
    raw_bytes,
    fallback_title: str = "KINDERGARTEN MATH",
    fallback_sub: str = "US Curriculum • Medium",
    font_path: Path | None = None,
    logo_bytes: bytes | None = None,
) -> bytes:
    if isinstance(raw_bytes, (bytes, bytearray)) and len(raw_bytes) > 100:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as im:
                im.verify()
            return bytes(raw_bytes)
        except Exception:
            pass
    return _render_bold_tpt_cover_png(
        CoverDesignPlan(headline=fallback_title, subheadline=fallback_sub),
        preview_pngs=[],
        font_path=font_path,
        logo_bytes=logo_bytes,
    )


def _download_tpt_font_ttf(label: str, css_family: str) -> Path | None:
    try:
        safe_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", label).strip("_") or "tpt_font"
        dest = FONT_CACHE_DIR / f"{safe_stem}.ttf"
        if dest.exists() and dest.stat().st_size > 8000:
            return dest

        css_url = f"https://fonts.googleapis.com/css2?family={css_family}&display=swap"
        req = urllib.request.Request(
            css_url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 6.1; WOW64; rv:40.0) Gecko/20100101 Firefox/40.0"
            },
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            css_text = resp.read().decode("utf-8", errors="ignore")

        ttf_url = None
        for line in css_text.splitlines():
            if "src:" in line and "https://fonts.gstatic.com/" in line:
                start = line.find("https://fonts.gstatic.com/")
                end = line.find(")", start)
                if start != -1 and end != -1:
                    cand = line[start:end].strip("'\"")
                    if cand:
                        ttf_url = cand
                        break

        if not ttf_url:
            return None

        f_req = urllib.request.Request(ttf_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(f_req, timeout=10) as f_resp:
            content = f_resp.read()
        if len(content) > 8000:
            dest.write_bytes(content)
            return dest
    except Exception:
        return None
    return None


@st.cache_data(show_spinner=False)
def _prepare_tpt_15_fonts_cached() -> dict[str, str]:
    ready: dict[str, str] = {}
    local_fonts = discover_available_fonts()
    local_norm = {
        re.sub(r"[^a-z0-9]+", "", k.lower()): v
        for k, v in local_fonts.items()
    }
    for label, css_fam in TPT_15_FONTS:
        fam_key = re.sub(r"[^a-z0-9]+", "", css_fam.split(":")[0].lower())
        matched = None
        for nk, npath in local_norm.items():
            if fam_key and fam_key in nk and Path(npath).exists():
                matched = npath
                break
        if matched:
            ready[label] = matched
            continue
        dl = _download_tpt_font_ttf(label, css_fam)
        if dl and dl.exists():
            ready[label] = str(dl)
    return ready


def _resolve_font_override(
    font_choice: str,
    custom_font_path: Path | None,
    tpt_ready_map: dict[str, str],
) -> Path | None:
    if custom_font_path and Path(custom_font_path).exists():
        return Path(custom_font_path)
    if font_choice in tpt_ready_map and Path(tpt_ready_map[font_choice]).exists():
        return Path(tpt_ready_map[font_choice])
    for lbl, css_fam in TPT_15_FONTS:
        if lbl == font_choice:
            dl = _download_tpt_font_ttf(lbl, css_fam)
            if dl and dl.exists():
                return dl
    return None


def _save_uploaded_files(uploaded_files, subdir: str) -> list[Path]:
    saved: list[Path] = []
    if not uploaded_files:
        return saved
    target_dir = UPLOAD_TEMP_DIR / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    for uf in uploaded_files:
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", uf.name)
        dest = target_dir / safe_name
        dest.write_bytes(uf.getvalue())
        saved.append(dest)
    return saved


def _render_pdf_to_png_bytes_list(
    pdf_bytes: bytes,
    zoom: float = 1.2,
    page_indices: list[int] | None = None,
) -> list[tuple[int, bytes]]:
    if not fitz or not pdf_bytes:
        return []
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception:
        return []
    out: list[tuple[int, bytes]] = []
    mat = fitz.Matrix(zoom, zoom)
    total = len(doc)
    indices = page_indices if page_indices is not None else list(range(total))
    for idx in indices:
        if 0 <= idx < total:
            pix = doc[idx].get_pixmap(matrix=mat, alpha=False)
            out.append((idx + 1, _ensure_valid_image_bytes(pix.tobytes("png"), fallback_title=f"Page {idx + 1}")))
    doc.close()
    return out


def _get_secret(key: str, default: str = "") -> str:
    try:
        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return os.environ.get(key, default)


def _build_safe_config(**kwargs):
    try:
        valid_keys = set(inspect.signature(WorksheetConfig).parameters.keys())
        filtered = {k: v for k, v in kwargs.items() if k in valid_keys}
        cfg_obj = WorksheetConfig(**filtered)
    except Exception:
        cfg_obj = _FallbackConfig()
    for k, v in kwargs.items():
        try:
            setattr(cfg_obj, k, v)
        except Exception:
            pass
    return cfg_obj


def _item_sig(page_kind: str, item: dict) -> str:
    if callable(_wg_item_signature) and isinstance(item, dict):
        enriched = dict(item)
        if not enriched.get("kind"):
            enriched["kind"] = page_kind
        return _wg_item_signature(enriched)
    compact = {
        k: (str(v)[:60] if not isinstance(v, (dict, list)) else str(v)[:100])
        for k, v in sorted(item.items())
        if k != "idx"
    }
    return f"{page_kind}|raw={json.dumps(compact, ensure_ascii=False, sort_keys=True)}"


def _count_duplicate_issues(pages: list) -> tuple[int, int]:
    within_page_dups = 0
    cross_page_dups = 0
    seen_all: set[str] = set()
    for p in pages:
        seen_in_page: set[str] = set()
        for it in getattr(p, "items", []):
            sig = _item_sig(p.format_kind, it)
            if sig in seen_in_page:
                within_page_dups += 1
            else:
                seen_in_page.add(sig)

            if sig in seen_all:
                cross_page_dups += 1
            else:
                seen_all.add(sig)
    return within_page_dups, cross_page_dups


def _enforce_strict_dedup(
    pages: list,
    cfg,
    categories_map: dict[str, list[Path]],
    seed_val: int,
) -> tuple[list, int]:
    if callable(_wg_deduplicate_packet):
        before_w, before_c = _count_duplicate_issues(pages)
        deduped = _wg_deduplicate_packet(pages, cfg, categories_map, rng=random.Random(int(seed_val) + 9091))
        after_w, after_c = _count_duplicate_issues(deduped)
        changed = max(0, (before_w + before_c) - (after_w + after_c))
        return deduped, changed
    return pages, 0


def _audit_packet_full(pages: list) -> dict:
    seen_all: set[str] = set()
    total_items = 0
    unique_items = 0
    within_page_dups = 0
    cross_page_dups = 0
    per_page_rows: list[dict] = []

    for p in pages:
        seen_in_page: set[str] = set()
        p_items = getattr(p, "items", []) or []
        p_w_dup = 0
        p_c_dup = 0
        for it in p_items:
            total_items += 1
            sig = _item_sig(p.format_kind, it)
            if sig in seen_in_page:
                within_page_dups += 1
                p_w_dup += 1
            else:
                seen_in_page.add(sig)

            if sig in seen_all:
                cross_page_dups += 1
                p_c_dup += 1
            else:
                seen_all.add(sig)
                unique_items += 1

        per_page_rows.append({
            "หน้า": getattr(p, "page_num", 0),
            "หัวข้อ": getattr(p, "title", ""),
            "รูปแบบ": getattr(p, "format_kind", ""),
            "จำนวนข้อ": len(p_items),
            "ซ้ำในหน้า": p_w_dup,
            "ซ้ำข้ามหน้า": p_c_dup,
        })

    return {
        "total_pages": len(pages),
        "total_items": total_items,
        "unique_items": unique_items,
        "within_page_dups": within_page_dups,
        "cross_page_dups": cross_page_dups,
        "total_dups": within_page_dups + cross_page_dups,
        "per_page": per_page_rows,
    }


def _build_standard_artifacts(
    pages_data: list,
    cfg,
    effective_font_path: Path | None,
    include_answer_key: bool,
    categories_map: dict[str, list[Path]],
    seed_val: int,
    cover_plan: CoverDesignPlan,
    listing_plan: ListingDesignPlan,
    ai_cover_bytes: bytes | None = None,
    headline_scale: float = 1.15,
    subheadline_scale: float = 1.1,
    logo_bytes: bytes | None = None,
) -> dict:
    full_pdf = render_pdf_from_pages(
        pages_data,
        cfg,
        custom_font_path=effective_font_path,
        include_answer_key=include_answer_key,
    )
    ws_only_pdf = render_pdf_from_pages(
        pages_data,
        cfg,
        custom_font_path=effective_font_path,
        include_answer_key=False,
    )
    preview_page_nums = select_4_preview_pages(pages_data)
    preview_pdf = render_pdf_from_pages(
        pages_data,
        cfg,
        custom_font_path=effective_font_path,
        page_subset=preview_page_nums,
        include_answer_key=False,
    )

    preview_pngs: list[tuple[int, bytes]] = []
    if fitz and ws_only_pdf:
        try:
            doc_full = fitz.open(stream=ws_only_pdf, filetype="pdf")
            for p_num in preview_page_nums:
                if 1 <= p_num <= len(doc_full):
                    pix = doc_full[p_num - 1].get_pixmap(matrix=fitz.Matrix(1.25, 1.25), alpha=False)
                    preview_pngs.append((p_num, _ensure_valid_image_bytes(pix.tobytes("png"), fallback_title=f"Page {p_num}")))
            doc_full.close()
        except Exception:
            preview_pngs = []

    cover_first_3 = [item for item in preview_pngs if item[0] in (1, 2, 3)][:3]
    if len(cover_first_3) < 3 and ws_only_pdf:
        extra_3 = _render_pdf_to_png_bytes_list(ws_only_pdf, zoom=1.15, page_indices=[0, 1, 2])
        for num, b in extra_3:
            if all(existing_num != num for existing_num, _ in cover_first_3):
                cover_first_3.append((num, b))
                if len(cover_first_3) == 3:
                    break

    if ai_cover_bytes:
        cover_png = _ensure_valid_image_bytes(
            ai_cover_bytes,
            font_path=effective_font_path,
            logo_bytes=logo_bytes,
        )
    else:
        raw_cover = _render_bold_tpt_cover_png(
            cover_plan=cover_plan,
            preview_pngs=cover_first_3,
            font_path=effective_font_path,
            total_pages_count=len(pages_data),
            headline_scale=headline_scale,
            subheadline_scale=subheadline_scale,
            size_px=1200,
            logo_bytes=logo_bytes,
        )
        cover_png = _ensure_valid_image_bytes(
            raw_cover,
            fallback_title=getattr(cover_plan, "headline", "KINDERGARTEN MATH"),
            fallback_sub=getattr(cover_plan, "subheadline", "US Curriculum • Medium"),
            font_path=effective_font_path,
            logo_bytes=logo_bytes,
        )

    listing_dict = {
        "title": getattr(listing_plan, "title", ""),
        "tags": getattr(listing_plan, "tags", ""),
        "description": getattr(listing_plan, "description", ""),
    }
    zip_bytes = build_zip_bundle(full_pdf, preview_pdf, cover_png, preview_pngs, listing_dict, int(seed_val))
    return {
        "full_pdf": full_pdf,
        "preview_pdf": preview_pdf,
        "preview_page_nums": preview_page_nums,
        "cover_png": cover_png,
        "preview_pngs": preview_pngs,
        "listing_kit": listing_dict,
        "zip_bytes": zip_bytes,
    }


persisted_init = _load_persisted_state()
secret_gemini_key = _get_secret("GEMINI_API_KEY", "").strip()
saved_gemini_key = str(persisted_init.get("gemini_api_key") or "").strip()
saved_gemini_model = str(persisted_init.get("gemini_model") or LATEST_GEMINI_MODEL).strip()
if "2.5" in saved_gemini_model:
    saved_gemini_model = LATEST_GEMINI_MODEL
saved_gemini_ok = bool(persisted_init.get("gemini_connected") and (saved_gemini_key or secret_gemini_key))

if "std_seed_val" not in st.session_state:
    st.session_state["std_seed_val"] = _generate_fresh_seed()
if "auto_run_counter" not in st.session_state:
    st.session_state["auto_run_counter"] = 1
if "topic_variant_offsets" not in st.session_state:
    st.session_state["topic_variant_offsets"] = {}
if "active_font_choice" not in st.session_state:
    saved_font = str(persisted_init.get("active_font_choice") or TPT_15_FONTS[0][0])
    st.session_state["active_font_choice"] = saved_font
if "active_frame_choice" not in st.session_state:
    saved_frame = str(persisted_init.get("active_frame_choice") or list(FRAME_OPTIONS.keys())[0])
    st.session_state["active_frame_choice"] = saved_frame if saved_frame in FRAME_OPTIONS else list(FRAME_OPTIONS.keys())[0]
if "gemini_conn_state" not in st.session_state:
    initial_key = saved_gemini_key or secret_gemini_key
    st.session_state["gemini_conn_state"] = {
        "connected": saved_gemini_ok,
        "api_key": initial_key,
        "model": saved_gemini_model,
        "message": (
            f"เชื่อมต่อ {saved_gemini_model} สำเร็จแล้ว"
            if saved_gemini_ok
            else "ยังไม่เชื่อมต่อ Gemini API"
        ),
    }
if "ai_cover_png_bytes" not in st.session_state:
    st.session_state["ai_cover_png_bytes"] = None
if "ai_cover_msg" not in st.session_state:
    st.session_state["ai_cover_msg"] = ""
if "cover_headline_scale" not in st.session_state:
    st.session_state["cover_headline_scale"] = 1.15
if "cover_subheadline_scale" not in st.session_state:
    st.session_state["cover_subheadline_scale"] = 1.1
if "dedup_status_msg" not in st.session_state:
    st.session_state["dedup_status_msg"] = ""
if "idea_mix_msg" not in st.session_state:
    st.session_state["idea_mix_msg"] = ""
if "gemini_pack_msg" not in st.session_state:
    st.session_state["gemini_pack_msg"] = ""
if "cat_manage_msg" not in st.session_state:
    st.session_state["cat_manage_msg"] = ""
if "logo_manage_msg" not in st.session_state:
    st.session_state["logo_manage_msg"] = ""

active_logo_bytes = _load_persistent_logo_bytes()

st.markdown("## 🐾 Happy Paws Learning — Worksheet Studio")
st.caption(
    '8.5" x 11" US Letter • สร้างและตรวจโจทย์ซ้ำอัตโนมัติ • '
    "หน้าปกแสดงใบงานใหญ่เรียงไม่ทับกัน + Happy Paws Learning และโลโก้"
)

initial_key_input = st.session_state["gemini_conn_state"]["api_key"] or secret_gemini_key

with st.sidebar:
    st.header("1. เชื่อมต่อ Gemini API")
    user_gemini_key = st.text_input(
        "GEMINI_API_KEY",
        value=initial_key_input,
        type="password",
        key="gemini_key_input",
    )
    active_gemini_key = (user_gemini_key or secret_gemini_key).strip()
    conn_state = st.session_state["gemini_conn_state"]

    if active_gemini_key and (not conn_state["connected"] or conn_state["api_key"] != active_gemini_key):
        ok, mdl, msg = test_and_cache_gemini_connection(active_gemini_key)
        st.session_state["gemini_conn_state"] = {
            "connected": ok,
            "api_key": active_gemini_key,
            "model": mdl,
            "message": msg,
        }
        _save_persisted_state({
            "gemini_api_key": active_gemini_key,
            "gemini_model": mdl,
            "gemini_connected": ok,
        })
        conn_state = st.session_state["gemini_conn_state"]

    c_test, c_clear = st.columns(2)
    with c_test:
        if st.button("ทดสอบเชื่อมต่อ Gemini", key="btn_test_gemini", use_container_width=True):
            ok, mdl, msg = test_and_cache_gemini_connection(active_gemini_key)
            st.session_state["gemini_conn_state"] = {
                "connected": ok,
                "api_key": active_gemini_key,
                "model": mdl,
                "message": msg,
            }
            _save_persisted_state({
                "gemini_api_key": active_gemini_key,
                "gemini_model": mdl,
                "gemini_connected": ok,
            })
            conn_state = st.session_state["gemini_conn_state"]
    with c_clear:
        if st.button("ล้าง Key", key="btn_clear_gemini", use_container_width=True):
            st.session_state["gemini_conn_state"] = {
                "connected": False,
                "api_key": "",
                "model": LATEST_GEMINI_MODEL,
                "message": "ล้าง Key แล้ว",
            }
            _save_persisted_state({
                "gemini_api_key": "",
                "gemini_model": LATEST_GEMINI_MODEL,
                "gemini_connected": False,
            })
            st.rerun()

    if conn_state["connected"]:
        st.success(conn_state["message"])
    else:
        st.caption(conn_state["message"])

    st.divider()
    st.header("2. ระดับชั้น • หัวข้อ • ความยาก • จำนวนหน้า")

    grade_list = list(GRADE_LEVELS.keys())
    default_g_idx = grade_list.index(str(persisted_init.get("grade_level"))) if str(persisted_init.get("grade_level")) in grade_list else 1
    grade_level = st.selectbox("ระดับชั้น (Grade Level)", grade_list, index=default_g_idx, key="grade_select")
    _save_persisted_state({"grade_level": grade_level})

    grade_topics_map = get_topics_for_grade(grade_level)
    topic_keys = list(grade_topics_map.keys())
    topic_mode_options = ["ทุกหัวข้อในระดับชั้นนี้", "เลือกหลายหัวข้อเอง", "พิมพ์หัวข้อเอง (Custom Topic)"]
    default_tm_idx = int(persisted_init.get("topic_mode_idx", 0))
    if not (0 <= default_tm_idx < len(topic_mode_options)):
        default_tm_idx = 0
    topic_mode = st.radio(
        "โหมดเลือกหัวข้อ",
        topic_mode_options,
        index=default_tm_idx,
        key="topic_mode_radio",
    )
    _save_persisted_state({"topic_mode_idx": topic_mode_options.index(topic_mode)})

    custom_topic = ""
    selected_topics: list[str] = list(topic_keys)
    topic_choice = "ALL_IN_GRADE"

    if topic_mode == "พิมพ์หัวข้อเอง (Custom Topic)":
        topic_choice = "CUSTOM_TOPIC"
        custom_topic = st.text_input(
            "พิมพ์หัวข้อที่ต้องการ",
            value=str(persisted_init.get("custom_topic") or "Count & Add within 10"),
            key="custom_topic_input",
        )
        _save_persisted_state({"custom_topic": custom_topic})
        selected_topics = ["CUSTOM_TOPIC"]
    elif topic_mode == "เลือกหลายหัวข้อเอง":
        topic_choice = "MULTI_TOPIC"
        saved_sel = [t for t in (persisted_init.get("selected_topics") or []) if t in topic_keys]
        selected_topics = st.multiselect(
            "เลือกหัวข้อ (เลือกได้หลายหัวข้อ)",
            options=topic_keys,
            default=saved_sel or topic_keys[: min(3, len(topic_keys))],
            format_func=lambda k: grade_topics_map[k][0],
            key="multi_topic_select",
        )
        if not selected_topics:
            selected_topics = list(topic_keys)
        _save_persisted_state({"selected_topics": selected_topics})

    diff_list = list(DIFFICULTY_PROFILES.keys())
    default_d_idx = diff_list.index(str(persisted_init.get("difficulty"))) if str(persisted_init.get("difficulty")) in diff_list else 1
    difficulty = st.select_slider("ระดับความยาก", options=diff_list, value=diff_list[default_d_idx], key="diff_slider")
    _save_persisted_state({"difficulty": difficulty})

    total_pages = int(
        st.slider(
            "จำนวนหน้าใบงาน",
            min_value=1,
            max_value=50,
            value=int(persisted_init.get("total_pages") or 25),
            step=1,
            key="pages_slider",
        )
    )
    _save_persisted_state({"total_pages": total_pages})

    order_options = ["Varied Every Page", "Grouped by Topic"]
    default_ord_idx = order_options.index(str(persisted_init.get("topic_order_mode"))) if str(persisted_init.get("topic_order_mode")) in order_options else 0
    topic_order_mode = st.selectbox("การจัดลำดับหน้า", order_options, index=default_ord_idx, key="order_mode_select")
    _save_persisted_state({"topic_order_mode": topic_order_mode})

    include_answer_key = st.checkbox(
        "รวมหน้าเฉลย (Answer Key ท้ายเล่ม)",
        value=bool(persisted_init.get("include_answer_key", True)),
        key="include_ans_key_cb",
    )
    _save_persisted_state({"include_answer_key": include_answer_key})

    st.divider()
    st.header("3. กรอบใบงาน และ ฟอนต์ (15 ฟอนต์ TpT)")

    frame_names = list(FRAME_OPTIONS.keys())
    if st.session_state["active_frame_choice"] not in frame_names:
        st.session_state["active_frame_choice"] = frame_names[0]
    cur_frame_idx = frame_names.index(st.session_state["active_frame_choice"])

    def _on_frame_dropdown_change():
        chosen = st.session_state["frame_dropdown_main"]
        st.session_state["active_frame_choice"] = chosen
        st.session_state["quick_1p_frame"] = chosen
        _save_persisted_state({"active_frame_choice": chosen})

    frame_style = st.selectbox(
        "กรอบใบงาน",
        options=frame_names,
        index=cur_frame_idx,
        key="frame_dropdown_main",
        on_change=_on_frame_dropdown_change,
    )
    st.session_state["active_frame_choice"] = frame_style

    tpt_ready_fonts = _prepare_tpt_15_fonts_cached()
    tpt_font_labels = [lbl for lbl, _ in TPT_15_FONTS]
    if st.session_state["active_font_choice"] not in tpt_font_labels:
        st.session_state["active_font_choice"] = tpt_font_labels[0]
    cur_font_idx = tpt_font_labels.index(st.session_state["active_font_choice"])

    def _on_font_dropdown_change():
        chosen_f = st.session_state["font_dropdown_15"]
        st.session_state["active_font_choice"] = chosen_f
        st.session_state["quick_1p_font"] = chosen_f
        _save_persisted_state({"active_font_choice": chosen_f})

    font_choice = st.selectbox(
        "เลือกฟอนต์ (15 ฟอนต์ TpT)",
        options=tpt_font_labels,
        index=cur_font_idx,
        key="font_dropdown_15",
        on_change=_on_font_dropdown_change,
    )
    st.session_state["active_font_choice"] = font_choice

    uploaded_font_files = st.file_uploader(
        "หรืออัปโหลดฟอนต์เอง (.ttf)",
        type=["ttf"],
        accept_multiple_files=False,
        key="custom_font_uploader",
    )
    saved_custom_fonts = _save_uploaded_files([uploaded_font_files] if uploaded_font_files else [], "fonts")
    custom_font_path = saved_custom_fonts[0] if saved_custom_fonts else None
    effective_font_path = _resolve_font_override(font_choice, custom_font_path, tpt_ready_fonts)

    st.divider()
    st.header("4. จัดการหมวดหมู่รูป & โลโก้")

    persisted_cats_meta = _load_persistent_categories_meta()
    extra_cat_dirs = {k: Path(v) for k, v in persisted_cats_meta.items()}
    categories_map = scan_categorized_images(extra_category_dirs=extra_cat_dirs)
    all_cat_names = list(categories_map.keys())
    saved_cat_sel = [c for c in (persisted_init.get("selected_categories") or []) if c in all_cat_names]
    selected_categories = st.multiselect(
        "หมวดหมู่รูปภาพที่ใช้สร้างใบงาน",
        options=all_cat_names,
        default=saved_cat_sel or all_cat_names,
        key="cat_multiselect",
    )
    if not selected_categories and all_cat_names:
        selected_categories = list(all_cat_names)
    _save_persisted_state({"selected_categories": selected_categories})

    new_cat_name = st.text_input("สร้างหมวดหมู่ใหม่", value="", placeholder="เช่น Animals, Fruits, Space", key="new_cat_name_input")
    if st.button("เพิ่มหมวดหมู่ใหม่", key="btn_create_cat", use_container_width=True):
        ok_cat, msg_cat = _create_persistent_category(new_cat_name)
        st.session_state["cat_manage_msg"] = msg_cat
        if ok_cat:
            persisted_cats_meta = _load_persistent_categories_meta()
            if new_cat_name.strip() not in (persisted_init.get("selected_categories") or []):
                cur_sel = list(st.session_state.get("cat_multiselect") or [])
                if new_cat_name.strip() not in cur_sel:
                    cur_sel.append(new_cat_name.strip())
                    _save_persisted_state({"selected_categories": cur_sel})
            st.rerun()

    target_cat_choices = list(persisted_cats_meta.keys()) or all_cat_names or ["General"]
    upload_target_cat = st.selectbox("เลือกหมวดหมู่ที่จะอัปโหลดรูปเข้า", options=target_cat_choices, key="upload_target_cat_select")
    cat_upload_files = st.file_uploader(
        "อัปโหลดรูปภาพเข้าหมวดหมู่",
        type=["png", "jpg", "jpeg", "webp"],
        accept_multiple_files=True,
        key="cat_img_uploader",
    )
    if st.button("บันทึกรูปเข้าหมวดหมู่", key="btn_save_cat_imgs", use_container_width=True):
        saved_n = _save_files_to_persistent_category(cat_upload_files, upload_target_cat)
        st.session_state["cat_manage_msg"] = (
            f"บันทึกรูป {saved_n} ไฟล์เข้าหมวดหมู่ '{upload_target_cat}' เรียบร้อยแล้ว"
            if saved_n > 0
            else "กรุณาเลือกไฟล์รูปภาพก่อนกดบันทึก"
        )
        if saved_n > 0:
            st.rerun()

    if st.session_state["cat_manage_msg"]:
        st.caption(st.session_state["cat_manage_msg"])

    st.markdown("**โลโก้บนหน้าปก (มุมล่างขวา)**")
    logo_upload = st.file_uploader(
        "อัปโหลดรูปโลโก้ใหม่",
        type=["png", "jpg", "jpeg", "webp"],
        accept_multiple_files=False,
        key="logo_uploader",
    )
    if logo_upload is not None:
        if _save_persistent_logo_bytes(logo_upload.getvalue()):
            active_logo_bytes = _load_persistent_logo_bytes()
            st.session_state["logo_manage_msg"] = f"อัปโหลดและบันทึกโลโก้ '{logo_upload.name}' เรียบร้อยแล้ว"

    if active_logo_bytes:
        st.image(active_logo_bytes, caption="โลโก้ปัจจุบัน", width=110)
    if st.button("ลบโลโก้", key="btn_remove_logo", use_container_width=True):
        _clear_persistent_logo()
        active_logo_bytes = None
        st.session_state["logo_manage_msg"] = "ลบโลโก้ออกแล้ว"
        st.rerun()
    if st.session_state["logo_manage_msg"]:
        st.caption(st.session_state["logo_manage_msg"])


current_cycle_key = _topic_cycle_key(grade_level, topic_choice, custom_topic, selected_topics)
current_variant_offset = _get_variant_offset(current_cycle_key)

active_cfg = _build_safe_config(
    grade_level=grade_level,
    subject="Math",
    topic_choice=topic_choice,
    custom_topic=custom_topic,
    difficulty=difficulty,
    selected_topics=selected_topics,
    selected_categories=selected_categories,
    total_pages=total_pages,
    seed=int(st.session_state["std_seed_val"]),
    variant_offset=current_variant_offset,
    topic_order_mode=topic_order_mode,
    include_answer_key=include_answer_key,
    frame_style=frame_style,
    font_choice=font_choice,
)

packet_gen_key = (
    grade_level,
    topic_choice,
    custom_topic,
    tuple(selected_topics),
    difficulty,
    tuple(selected_categories),
    int(total_pages),
    int(st.session_state["std_seed_val"]),
    int(current_variant_offset),
    topic_order_mode,
    int(st.session_state["auto_run_counter"]),
)

if st.session_state.get("std_packet_key") != packet_gen_key or "std_pages_data" not in st.session_state:
    raw_pages = generate_packet_data(active_cfg, categories_map)
    dedup_pages, _ = _enforce_strict_dedup(raw_pages, active_cfg, categories_map, int(st.session_state["std_seed_val"]))
    st.session_state["std_pages_data"] = dedup_pages
    st.session_state["std_packet_key"] = packet_gen_key
    st.session_state["ai_cover_png_bytes"] = None
    st.session_state["ai_cover_msg"] = ""

pages_data = st.session_state["std_pages_data"]
audit_summary = _audit_packet_full(pages_data)

top_b1, top_b2, top_b3 = st.columns([1.4, 1.3, 1.3])
with top_b1:
    if st.button("🎲 สุ่มชุดโจทย์ใหม่ทั้งหมด", key="btn_new_packet_top", type="primary", use_container_width=True):
        st.session_state["std_seed_val"] = _generate_fresh_seed()
        _advance_variant_offset(current_cycle_key, step=1)
        st.session_state["auto_run_counter"] += 1
        st.session_state["ai_cover_png_bytes"] = None
        st.session_state["dedup_status_msg"] = "สร้างชุดโจทย์ใหม่เรียบร้อยแล้ว"
        st.rerun()

with top_b2:
    if st.button("🧹 ตรวจและแก้โจทย์ซ้ำทั้งชุด", key="btn_fix_all_dups_top", use_container_width=True):
        fixed_pages, fixed_cnt = _enforce_strict_dedup(
            pages_data, active_cfg, categories_map, int(st.session_state["std_seed_val"]) + 555
        )
        st.session_state["std_pages_data"] = fixed_pages
        st.session_state["ai_cover_png_bytes"] = None
        st.session_state["dedup_status_msg"] = (
            f"แก้โจทย์ซ้ำเสร็จสิ้น ({fixed_cnt} จุด) — เหลือซ้ำในหน้า {_audit_packet_full(fixed_pages)['within_page_dups']} / ซ้ำข้ามหน้า {_audit_packet_full(fixed_pages)['cross_page_dups']}"
        )
        st.rerun()

with top_b3:
    st.metric("สถานะโจทย์ซ้ำ (ในหน้า / ข้ามหน้า)", f"{audit_summary['within_page_dups']} / {audit_summary['cross_page_dups']}")

if st.session_state["dedup_status_msg"]:
    st.info(st.session_state["dedup_status_msg"])

g_tag_now = GRADE_LEVELS.get(grade_level, {}).get("grade_tag", grade_level)
default_cover_plan = CoverDesignPlan(
    headline=f"{g_tag_now.upper()} MATH",
    subheadline=f"{g_tag_now} • {difficulty}",
    badge_text="NO PREP PRINTABLE",
    theme_label="Clean Bright Math",
    bg_top_rgb=(214, 243, 255),
    bg_bot_rgb=(255, 246, 224),
    accent_rgb=(20, 110, 150),
    source="Default",
)
default_listing_kit = build_tpt_listing_kit(active_cfg, pages_data)
default_listing_plan = ListingDesignPlan(
    title=default_listing_kit.get("title", ""),
    tags=default_listing_kit.get("tags", ""),
    description=default_listing_kit.get("description", ""),
    source="Default",
)

logo_sig_val = hashlib.md5(active_logo_bytes).hexdigest() if active_logo_bytes else "no_logo"
ai_cov_sig_val = hashlib.md5(st.session_state["ai_cover_png_bytes"]).hexdigest() if st.session_state["ai_cover_png_bytes"] else "no_ai_cov"

art_cache_key = (
    packet_gen_key,
    frame_style,
    font_choice,
    str(effective_font_path or ""),
    bool(include_answer_key),
    float(st.session_state["cover_headline_scale"]),
    float(st.session_state["cover_subheadline_scale"]),
    logo_sig_val,
    ai_cov_sig_val,
    tuple((p.title, p.instruction, p.layout_id, p.accent_hex, len(p.items)) for p in pages_data),
)

if st.session_state.get("std_art_key") != art_cache_key or "std_artifacts" not in st.session_state:
    st.session_state["std_artifacts"] = _build_standard_artifacts(
        pages_data=pages_data,
        cfg=active_cfg,
        effective_font_path=effective_font_path,
        include_answer_key=include_answer_key,
        categories_map=categories_map,
        seed_val=int(st.session_state["std_seed_val"]),
        cover_plan=default_cover_plan,
        listing_plan=default_listing_plan,
        ai_cover_bytes=st.session_state["ai_cover_png_bytes"],
        headline_scale=float(st.session_state["cover_headline_scale"]),
        subheadline_scale=float(st.session_state["cover_subheadline_scale"]),
        logo_bytes=active_logo_bytes,
    )
    st.session_state["std_art_key"] = art_cache_key

artifacts = st.session_state["std_artifacts"]

tab1, tab2, tab3, tab4, tab5 = st.tabs([
    "⚡ พรีวิว 1 ใบ",
    "🖼️ หน้าปก & 4 หน้าตัวอย่าง",
    "📄 พรีวิวทุกหน้า",
    "✏️ แก้ไขโจทย์รายข้อ/รายหน้า",
    "📦 ดาวน์โหลด & รายละเอียด TpT",
])

with tab1:
    st.subheader("พรีวิว 1 ใบ (ปรับกรอบ/ฟอนต์/สุ่มใหม่ได้ทันที)")
    q_c1, q_c2, q_c3 = st.columns([1.4, 1.4, 1.0])

    with q_c1:
        def _on_quick_frame_change():
            qf = st.session_state["quick_1p_frame"]
            st.session_state["active_frame_choice"] = qf
            st.session_state["frame_dropdown_main"] = qf
            _save_persisted_state({"active_frame_choice": qf})

        st.selectbox(
            "กรอบใบงาน (Quick)",
            options=frame_names,
            index=frame_names.index(st.session_state["active_frame_choice"]),
            key="quick_1p_frame",
            on_change=_on_quick_frame_change,
        )

    with q_c2:
        def _on_quick_font_change():
            qfn = st.session_state["quick_1p_font"]
            st.session_state["active_font_choice"] = qfn
            st.session_state["font_dropdown_15"] = qfn
            _save_persisted_state({"active_font_choice": qfn})

        st.selectbox(
            "ฟอนต์ (Quick)",
            options=tpt_font_labels,
            index=tpt_font_labels.index(st.session_state["active_font_choice"]),
            key="quick_1p_font",
            on_change=_on_quick_font_change,
        )

    with q_c3:
        st.write("")
        st.write("")
        if st.button("🎲 สุ่มใบงานใหม่", key="btn_quick_reroll", use_container_width=True):
            st.session_state["std_seed_val"] = _generate_fresh_seed()
            _advance_variant_offset(current_cycle_key, step=1)
            st.session_state["auto_run_counter"] += 1
            st.rerun()

    sel_p_num = int(
        st.selectbox(
            "เลือกหน้าใบงานที่ต้องการดู",
            options=[p.page_num for p in pages_data],
            index=0,
            format_func=lambda n: f"หน้า {n} — {pages_data[n - 1].title}",
            key="quick_1p_page_select",
        )
    )
    show_ans_1p = st.checkbox("แสดงเฉลยบนหน้านี้", value=False, key="quick_1p_ans_cb")

    if show_ans_1p:
        single_pdf = render_pdf_from_pages(
            [pages_data[sel_p_num - 1]],
            active_cfg,
            custom_font_path=effective_font_path,
            page_subset=None,
            include_answer_key=True,
        )
        ans_pngs = _render_pdf_to_png_bytes_list(single_pdf, zoom=1.6, page_indices=[1])
        if ans_pngs:
            st.image(ans_pngs[0][1], caption=f"เฉลยหน้า {sel_p_num}", use_container_width=True)
    else:
        single_pdf = render_pdf_from_pages(
            pages_data,
            active_cfg,
            custom_font_path=effective_font_path,
            page_subset=[sel_p_num],
            include_answer_key=False,
        )
        one_pngs = _render_pdf_to_png_bytes_list(single_pdf, zoom=1.6, page_indices=[0])
        if one_pngs:
            st.image(one_pngs[0][1], caption=f"พรีวิวหน้า {sel_p_num}", use_container_width=True)

with tab2:
    st.subheader("หน้าปก 1:1 และ 4 หน้าตัวอย่าง (TpT Preview)")
    s_c1, s_c2 = st.columns(2)
    with s_c1:
        st.slider("ขนาดหัวข้อปก", min_value=0.8, max_value=1.5, step=0.05, key="cover_headline_scale")
    with s_c2:
        st.slider("ขนาดคำโปรยปก", min_value=0.8, max_value=1.5, step=0.05, key="cover_subheadline_scale")

    if st.button("✨ สร้างภาพปก 1:1 ใหม่", key="btn_gen_ai_cover"):
        cov_b, cov_msg = _generate_real_ai_cover_image(
            cfg=active_cfg,
            cover_plan=default_cover_plan,
            api_key=active_gemini_key,
            model_name=conn_state["model"],
            mascot_img_bytes=active_logo_bytes,
            font_path=effective_font_path,
            logo_bytes=active_logo_bytes,
        )
        st.session_state["ai_cover_png_bytes"] = cov_b
        st.session_state["ai_cover_msg"] = cov_msg
        st.rerun()

    if st.session_state["ai_cover_msg"]:
        st.success(st.session_state["ai_cover_msg"])

    st.image(artifacts["cover_png"], caption="หน้าปก 1:1 (1200x1200 px)", width=520)

    prev_pngs = artifacts.get("preview_pngs") or []
    if prev_pngs:
        st.markdown("**4 หน้าตัวอย่างสำหรับอัปโหลดลง TpT**")
        p_cols = st.columns(min(4, len(prev_pngs)))
        for idx_p, (p_num, p_bytes) in enumerate(prev_pngs[:4]):
            with p_cols[idx_p]:
                st.image(p_bytes, caption=f"หน้า {p_num}", use_container_width=True)

with tab3:
    st.subheader(f"พรีวิวทุกหน้า ({len(pages_data)} หน้า)")
    all_pngs = _render_pdf_to_png_bytes_list(artifacts["full_pdf"], zoom=1.1)
    if all_pngs:
        grid_cols = st.columns(3)
        for idx_a, (pg_i, png_b) in enumerate(all_pngs):
            with grid_cols[idx_a % 3]:
                st.image(png_b, caption=f"แผ่นที่ {pg_i}", use_container_width=True)
    else:
        st.info("ไม่สามารถเรนเดอร์ภาพพรีวิวหน้าได้ กรุณาดาวน์โหลดไฟล์ PDF โดยตรงในแท็บดาวน์โหลด")

with tab4:
    st.subheader("แก้ไขโจทย์รายข้อ / รายหน้า และตรวจสอบความซ้ำซ้อน")
    col_e1, col_e2, col_e3 = st.columns(3)
    with col_e1:
        p_edit = int(
            st.number_input(
                "เลือกหน้าที่ต้องการแก้",
                min_value=1,
                max_value=max(1, len(pages_data)),
                value=1,
                step=1,
                key="edit_page_num",
            )
        )
    max_items_in_page = max(1, len(pages_data[p_edit - 1].items)) if pages_data else 1
    with col_e2:
        i_edit = int(
            st.number_input(
                "เลือกข้อที่ต้องการแก้",
                min_value=1,
                max_value=max_items_in_page,
                value=1,
                step=1,
                key="edit_item_num",
            )
        )
    with col_e3:
        act_choice = st.selectbox(
            "การแก้ไขที่ต้องการ",
            options=[
                "แก้โจทย์ซ้ำในหน้านี้ (Fix Duplicate)",
                "สุ่มหน้านี้ใหม่ทั้งหมด (Regenerate Page)",
                "สุ่มรูปภาพข้อนี้ใหม่ (Change Picture)",
                "เปลี่ยนหัวข้อหน้านี้ (Title)",
                "เปลี่ยนคำสั่งหน้านี้ (Instruction)",
                "กำหนดตัวเลขเอง (Custom Numbers)",
            ],
            key="edit_action_select",
        )

    txt_edit = st.text_input("ข้อความหัวข้อ / คำสั่งใหม่ (ถ้าเลือกเปลี่ยนหัวข้อหรือคำสั่ง)", value="", key="edit_custom_text")
    n_col1, n_col2 = st.columns(2)
    with n_col1:
        num_a_edit = int(st.number_input("ตัวเลข A / จำนวน", min_value=1, max_value=100, value=5, key="edit_num_a"))
    with n_col2:
        num_b_edit = int(st.number_input("ตัวเลข B", min_value=1, max_value=100, value=3, key="edit_num_b"))

    if st.button("💾 บันทึกการแก้ไข", key="btn_apply_edit", type="primary"):
        patched_pages, patch_msg = apply_real_patch_to_pages(
            pages=pages_data,
            page_num=p_edit,
            item_num=i_edit,
            action_type=act_choice,
            custom_text=txt_edit,
            num_a=num_a_edit,
            num_b=num_b_edit,
            cfg=active_cfg,
            categories_map=categories_map,
        )
        st.session_state["std_pages_data"] = patched_pages
        st.session_state["ai_cover_png_bytes"] = None
        st.success(patch_msg)
        st.rerun()

    st.markdown("**ตารางสรุปความซ้ำซ้อนรายหน้า**")
    st.dataframe(audit_summary["per_page"], use_container_width=True, hide_index=True)

with tab5:
    st.subheader("ดาวน์โหลดไฟล์ทั้งหมด และรายละเอียดลงขาย TpT")
    d_c1, d_c2, d_c3 = st.columns(3)
    with d_c1:
        st.download_button(
            "⬇️ ดาวน์โหลด PDF ทั้งเล่ม",
            data=artifacts["full_pdf"],
            file_name=f"happy_paws_{g_tag_now.lower().replace(' ', '_')}_seed_{active_cfg.seed}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )
    with d_c2:
        st.download_button(
            "⬇️ ดาวน์โหลด 4 หน้าตัวอย่าง (PDF)",
            data=artifacts["preview_pdf"],
            file_name=f"tpt_4_page_preview_seed_{active_cfg.seed}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )
    with d_c3:
        st.download_button(
            "⬇️ ดาวน์โหลดชุด ZIP ทั้งหมด",
            data=artifacts["zip_bytes"],
            file_name=f"happy_paws_tpt_bundle_seed_{active_cfg.seed}.zip",
            mime="application/zip",
            use_container_width=True,
        )

    listing_info = artifacts.get("listing_kit") or default_listing_kit
    st.text_input("Listing Title", value=listing_info.get("title", ""), key="tpt_title_out")
    st.text_input("Tags", value=listing_info.get("tags", ""), key="tpt_tags_out")
    st.text_area("Description", value=listing_info.get("description", ""), height=220, key="tpt_desc_out")
