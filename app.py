"""Streamlit worksheet factory with real-time layout editing, Gemini assist, and PDF export."""

from __future__ import annotations

import io
import json
import os
import random
import re
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import streamlit as st
from PIL import Image, ImageDraw
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

try:
    import fitz  # PyMuPDF
except Exception:
    fitz = None

_CLONE_ENGINE_IMPORT_ERROR = ""
try:
    from clone_engine import (
        POPULAR_WORKSHEET_FONTS,
        CloneElement,
        ClonedPageTemplate,
        apply_editable_code_to_template,
        clone_worksheet_exact,
        edit_cloned_element,
        edit_worksheet_with_gemini_prompt,
        enforce_non_overlapping_layout,
        ensure_popular_font,
        generate_and_verify_standard_packets_with_gemini,
        mutate_cloned_pages,
        register_display_font,
        render_cloned_pdf,
        render_overlay_guide_png,
        template_to_editable_code,
    )
except Exception as exc:
    _CLONE_ENGINE_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"
    POPULAR_WORKSHEET_FONTS = {
        "Fredoka (ยอดฮิตใบงานเด็ก กลมน่ารัก)": [],
        "Nunito (ยอดฮิตอ่านง่าย สบายตา)": [],
        "Noto Sans Thai (ภาษาไทยอ่านง่าย มาตรฐาน)": [],
        "Sarabun (ภาษาไทยสุภาพ ใบงาน/แบบฝึกหัด)": [],
    }

    @dataclass
    class CloneElement:
        """Fallback element dataclass when clone_engine fails to import."""

        el_type: str = "text"
        x: float = 50.0
        y: float = 50.0
        w: float = 120.0
        h: float = 40.0
        text: str = ""
        num_val: int | None = None
        count: int = 1
        font_size: float = 12.0
        bold: bool = False
        align: str = "center"
        font_name: str = ""
        stroke_hex: str = "#0F172A"
        fill_hex: str = ""
        dashed: bool = False
        src: tuple[str, str | None] = ("bear", None)
        crop_bytes: bytes | None = None

    @dataclass
    class ClonedPageTemplate:
        """Fallback template dataclass when clone_engine fails to import."""

        width_px: int = 800
        height_px: int = 1000
        title: str = "Cloned Worksheet"
        border_stroke_hex: str = "#0F172A"
        elements: list[CloneElement] = field(default_factory=list)
        analysis_source: str = "Fallback"
        diagnostic_msg: str = ""

    def enforce_non_overlapping_layout(elements: list[CloneElement], margin: float = 24.0, gap: float = 8.0) -> list[CloneElement]:
        """Fallback layout helper."""
        return elements

    def ensure_popular_font(font_label: str) -> Path | None:
        """Fallback font resolver."""
        return None

    def register_display_font(font_choice: str = "Auto (Default)", custom_font_path: Path | str | None = None) -> str:
        """Fallback font registration."""
        return "Helvetica"

    def clone_worksheet_exact(image_bytes: bytes, mime_type: str = "image/png", gemini_api_key: str = "", preferred_model: str = "auto") -> ClonedPageTemplate:
        """Raise explicit error message if clone_engine failed to load."""
        raise RuntimeError(f"clone_engine.py โหลดไม่สำเร็จ: {_CLONE_ENGINE_IMPORT_ERROR}")

    def template_to_editable_code(page: ClonedPageTemplate) -> str:
        """Fallback code serializer."""
        return json.dumps({"title": page.title, "elements": []}, ensure_ascii=False, indent=2)

    def apply_editable_code_to_template(base_page: ClonedPageTemplate, code_text: str, image_lookup: dict[str, tuple[str, str | None]] | None = None) -> tuple[ClonedPageTemplate, str]:
        """Fallback code applier."""
        return base_page, "Fallback mode"

    def edit_worksheet_with_gemini_prompt(page: ClonedPageTemplate, instruction_prompt: str, api_key: str, preferred_model: str = "auto", available_image_names: list[str] | None = None) -> tuple[ClonedPageTemplate, str]:
        """Fallback prompt editor."""
        return page, "ไม่สามารถเรียก Gemini ได้ในโหมดสำรอง"

    def generate_and_verify_standard_packets_with_gemini(grade_level: str, subject: str, difficulty: str, topic_labels: list[str], total_pages: int, seed: int, api_key: str, preferred_model: str = "auto", available_image_names: list[str] | None = None) -> tuple[list[dict[str, Any]] | None, str]:
        """Fallback standard generator."""
        return None, "ไม่สามารถเรียก Gemini ได้ในโหมดสำรอง"

    def edit_cloned_element(page: ClonedPageTemplate, element_index: int, **kwargs: Any) -> ClonedPageTemplate:
        """Fallback element editor."""
        return page

    def render_overlay_guide_png(orig_bytes: bytes, page: ClonedPageTemplate, selected_idx: int = 0) -> bytes:
        """Fallback overlay renderer."""
        return orig_bytes

    def mutate_cloned_pages(base_tpl: ClonedPageTemplate, categories_map: dict[str, list[Path]], selected_categories: list[str], total_pages: int = 1, seed: int = 2026, swap_images: bool = True, swap_numbers: bool = True, swap_colors: bool = False) -> list[ClonedPageTemplate]:
        """Fallback page mutator."""
        return [base_tpl for _ in range(max(1, int(total_pages)))]

    def render_cloned_pdf(pages: list[ClonedPageTemplate], font_choice: str = "Auto (Default)", custom_font_path: Path | str | None = None) -> bytes:
        """Fallback PDF renderer."""
        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=letter)
        c.drawString(50, 720, "Fallback PDF")
        c.save()
        return buf.getvalue()


UPLOAD_TEMP_DIR = Path(tempfile.gettempdir()) / "happy_paws_factory_uploads"
UPLOAD_TEMP_DIR.mkdir(parents=True, exist_ok=True)


def _init_session_state() -> None:
    """Initialize all Streamlit session state variables cleanly."""
    defaults: dict[str, Any] = {
        "factory_mode": "โคลนใบงานและแก้ไขแบบเรียลไทม์",
        "gemini_api_key": os.environ.get("GEMINI_API_KEY", ""),
        "gemini_model": "auto",
        "font_choice": "Fredoka (ยอดฮิตใบงานเด็ก กลมน่ารัก)",
        "custom_font_path": None,
        "categories_map": {},
        "selected_categories": [],
        "last_sample_signature": None,
        "cloned_pages": [],
        "active_page_idx": 0,
        "selected_el_idx": 0,
        "clone_status_msg": "",
        "clone_editor_code": "",
        "prompt_edit_history": [],
        "standard_pages": [],
        "standard_note": "",
        "standard_pdf_bytes": None,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _github_raw_url(repo: str, branch: str, path_in_repo: str) -> str:
    """Build a raw GitHub content URL for a repository file path."""
    clean_repo = repo.strip().strip("/")
    clean_branch = (branch or "main").strip()
    clean_path = path_in_repo.strip().lstrip("/")
    return f"https://raw.githubusercontent.com/{clean_repo}/{clean_branch}/{clean_path}"


def _sync_github_assets_to_temp(repo: str, branch: str = "main", token: str | None = None) -> tuple[int, int]:
    """Download image assets and TTF fonts from GitHub into temporary directory."""
    if not repo or not repo.strip():
        return 0, 0
    api_url = f"https://api.github.com/repos/{repo.strip().strip('/')}/git/trees/{(branch or 'main').strip()}?recursive=1"
    headers = {"User-Agent": "HappyPawsSync/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token.strip()}"

    req = urllib.request.Request(api_url, headers=headers)
    with urllib.request.urlopen(req, timeout=25) as resp:
        tree_payload = json.loads(resp.read().decode("utf-8"))

    tree_items = tree_payload.get("tree") if isinstance(tree_payload, dict) else []
    img_count = 0
    font_count = 0
    img_exts = (".png", ".jpg", ".jpeg", ".webp")

    for item in tree_items or []:
        if not isinstance(item, dict) or item.get("type") != "blob":
            continue
        p_str = str(item.get("path", "") or "")
        lower_p = p_str.lower()
        is_asset_img = lower_p.endswith(img_exts)
        is_ttf = lower_p.endswith(".ttf")
        if not (is_asset_img or is_ttf):
            continue

        dest = UPLOAD_TEMP_DIR / "github_sync" / p_str
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists() or dest.stat().st_size == 0:
            raw_url = _github_raw_url(repo, branch, p_str)
            f_req = urllib.request.Request(raw_url, headers=headers)
            with urllib.request.urlopen(f_req, timeout=20) as f_resp:
                dest.write_bytes(f_resp.read())

        if is_ttf:
            font_count += 1
        else:
            img_count += 1

    return img_count, font_count


def _scan_local_categories(extra_dirs: list[Path] | None = None) -> dict[str, list[Path]]:
    """Scan local folders and uploaded directories for image categories."""
    categories: dict[str, list[Path]] = {}
    search_roots: list[Path] = [Path("."), UPLOAD_TEMP_DIR]
    if extra_dirs:
        for d in extra_dirs:
            if d and Path(d).exists():
                search_roots.append(Path(d))

    img_exts = {".png", ".jpg", ".jpeg", ".webp"}
    for root in search_roots:
        for dirpath, _, filenames in os.walk(root):
            p_dir = Path(dirpath)
            if any(part.startswith(".") or part in {"__pycache__", ".git", ".venv", "venv"} for part in p_dir.parts):
                continue
            imgs: list[Path] = []
            for fn in sorted(filenames):
                fp = p_dir / fn
                if fp.suffix.lower() in img_exts and fp.is_file():
                    imgs.append(fp)
            if imgs:
                cat_name = p_dir.name if p_dir != Path(".") else "Root Images"
                existing = categories.setdefault(cat_name, [])
                seen_paths = {str(x.resolve()) for x in existing if x.exists()}
                for im_p in imgs:
                    rp = str(im_p.resolve())
                    if rp not in seen_paths:
                        existing.append(im_p)
                        seen_paths.add(rp)

    if not categories:
        sample_dir = UPLOAD_TEMP_DIR / "default_tokens"
        sample_dir.mkdir(parents=True, exist_ok=True)
        for name, col in [("bear", "#DBEAFE"), ("cat", "#FEF3C7"), ("dog", "#DCFCE7"), ("bunny", "#FCE7F3")]:
            fp = sample_dir / f"{name}.png"
            if not fp.exists():
                im = Image.new("RGBA", (128, 128), (255, 255, 255, 0))
                dr = ImageDraw.Draw(im)
                dr.ellipse([18, 22, 110, 114], fill=col, outline="#1E293B", width=3)
                dr.ellipse([16, 12, 46, 42], fill=col, outline="#1E293B", width=3)
                dr.ellipse([82, 12, 112, 42], fill=col, outline="#1E293B", width=3)
                dr.ellipse([44, 52, 54, 62], fill="#0F172A")
                dr.ellipse([74, 52, 84, 62], fill="#0F172A")
                im.save(fp, format="PNG")
            categories.setdefault("Default Tokens", []).append(fp)

    return categories


def _pdf_bytes_to_preview_images(pdf_bytes: bytes, max_pages: int = 4) -> list[Image.Image]:
    """Convert PDF bytes to PIL images using PyMuPDF if available, else draw a clean summary page."""
    if not pdf_bytes:
        return []
    if fitz is not None:
        try:
            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            out_imgs: list[Image.Image] = []
            for idx in range(min(max_pages, len(doc))):
                page = doc[idx]
                pix = page.get_pixmap(dpi=130)
                im = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
                out_imgs.append(im)
            return out_imgs
        except Exception:
            pass

    im = Image.new("RGB", (612, 792), "#FFFFFF")
    dr = ImageDraw.Draw(im)
    dr.rectangle([28, 28, 584, 764], outline="#0F172A", width=2)
    dr.text((52, 64), "Worksheet PDF Ready — Download to view full pages", fill="#0F172A")
    return [im]


def _build_local_standard_pages(
    grade_level: str,
    subject: str,
    difficulty: str,
    topic_labels: list[str],
    total_pages: int,
    seed: int,
    categories_map: dict[str, list[Path]],
    selected_categories: list[str],
) -> tuple[list[dict[str, Any]], str]:
    """Build varied, grade-scaled worksheet pages locally when Gemini is not used."""
    rng = random.Random(int(seed))
    pool: list[str] = []
    for cat in selected_categories or list(categories_map.keys()):
        for p in categories_map.get(cat, []):
            pool.append(p.stem)
    if not pool:
        pool = ["bear", "cat", "dog", "bunny", "frog"]

    grade_num = 1
    m_grade = re.search(r"(\d+)", grade_level or "")
    if m_grade:
        grade_num = max(1, min(6, int(m_grade.group(1))))

    diff_low = (difficulty or "").lower()
    if "ง่าย" in diff_low or "easy" in diff_low:
        max_num = min(10, 5 + grade_num * 3)
    elif "ยาก" in diff_low or "hard" in diff_low or "ท้าทาย" in diff_low:
        max_num = min(500, 25 + grade_num * 45)
    else:
        max_num = min(120, 12 + grade_num * 18)

    topics = topic_labels or ["การนับและการบวก"]
    styles = [
        "นับจำนวนกลุ่มภาพและเขียนคำตอบ",
        "เติมตัวเลขที่หายไปในแบบรูป/ประโยคสัญลักษณ์",
        "เปรียบเทียบมากกว่า/น้อยกว่าหรือเท่ากับ",
        "โจทย์คำใบ้สั้นๆ ฝึกคิดวิเคราะห์",
        "ตรวจสอบความถูกต้องของคำตอบ",
    ]

    pages: list[dict[str, Any]] = []
    for p_idx in range(max(1, min(25, int(total_pages)))):
        topic = topics[p_idx % len(topics)]
        style = styles[(p_idx + rng.randint(0, len(styles) - 1)) % len(styles)]
        items: list[dict[str, Any]] = []

        for q_i in range(6):
            a = rng.randint(1, max(2, max_num))
            b = rng.randint(1, max(2, max_num))
            img_name = rng.choice(pool)
            if "ลบ" in topic or "-" in topic:
                if b > a:
                    a, b = b, a
                prompt_txt = f"{a} - {b} = ___"
                ans_txt = str(a - b)
            elif "คูณ" in topic or "×" in topic or "*" in topic:
                sa = rng.randint(2, max(3, min(12, 4 + grade_num * 2)))
                sb = rng.randint(2, max(3, min(12, 3 + grade_num * 2)))
                prompt_txt = f"{sa} × {sb} = ___"
                ans_txt = str(sa * sb)
                a, b = sa, sb
            elif "เปรียบเทียบ" in style:
                sym = ">" if a > b else ("<" if a < b else "=")
                prompt_txt = f"{a}   [   ]   {b}"
                ans_txt = sym
            elif "เติมตัวเลข" in style:
                step = rng.randint(1, max(2, grade_num * 2))
                prompt_txt = f"{a}, {a + step}, ___, {a + 3 * step}"
                ans_txt = str(a + 2 * step)
            else:
                prompt_txt = f"{a} + {b} = ___"
                ans_txt = str(a + b)

            items.append(
                {
                    "q_num": q_i + 1,
                    "prompt": prompt_txt,
                    "answer": ans_txt,
                    "count": max(1, min(9, (a % 8) + 1)),
                    "num_a": a,
                    "num_b": b,
                    "image_name": img_name,
                }
            )

        pages.append(
            {
                "page_num": p_idx + 1,
                "title": f"{grade_level} • {topic} (ชุดที่ {p_idx + 1})",
                "subtitle": f"ระดับความยาก: {difficulty} • รูปแบบ: {style}",
                "instruction": f"คำชี้แจง ({style}): พิจารณาโจทย์แต่ละข้อและเขียนคำตอบให้ถูกต้อง",
                "format_kind": style,
                "items": items,
            }
        )

    return pages, f"สร้างชุดโจทย์มาตรฐาน {len(pages)} หน้า (ปรับระดับตาม {grade_level} • {difficulty} และสลับรูปแบบหลากหลาย)"


def _render_standard_pdf(
    pages_data: list[dict[str, Any]],
    font_choice: str,
    custom_font_path: Path | str | None,
    include_answer_key: bool = True,
) -> bytes:
    """Render standard worksheet pages and optional answer key onto US Letter PDF."""
    resolved_font = custom_font_path
    if resolved_font is None and font_choice in POPULAR_WORKSHEET_FONTS:
        resolved_font = ensure_popular_font(font_choice)
    font_name = register_display_font(font_choice=font_choice, custom_font_path=resolved_font)

    w, h = letter
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)

    for p_idx, pg in enumerate(pages_data):
        if p_idx > 0:
            c.showPage()
        c.setStrokeColor(colors.HexColor("#0F172A"))
        c.setLineWidth(1.2)
        c.rect(28, 28, w - 56, h - 56, stroke=1, fill=0)

        c.setFont(font_name, 16)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.drawString(44, h - 58, str(pg.get("title", f"Worksheet {p_idx + 1}")))

        c.setFont(font_name, 10)
        c.setFillColor(colors.HexColor("#475569"))
        c.drawString(44, h - 76, str(pg.get("subtitle", "")))
        c.drawString(44, h - 94, str(pg.get("instruction", "")))

        y_cursor = h - 130
        for it in pg.get("items", []):
            if y_cursor < 80:
                break
            c.setStrokeColor(colors.HexColor("#CBD5E1"))
            c.rect(44, y_cursor - 52, w - 88, 60, stroke=1, fill=0)
            c.setFillColor(colors.HexColor("#0F172A"))
            c.setFont(font_name, 12)
            line_txt = f"ข้อ {it.get('q_num', '')}:  {it.get('prompt', '')}    [ภาพ: {it.get('image_name', '')} x{it.get('count', 1)}]"
            c.drawString(56, y_cursor - 26, line_txt)
            y_cursor -= 74

    if include_answer_key and pages_data:
        c.showPage()
        c.setStrokeColor(colors.HexColor("#0F172A"))
        c.setLineWidth(1.2)
        c.rect(28, 28, w - 56, h - 56, stroke=1, fill=0)
        c.setFont(font_name, 15)
        c.setFillColor(colors.HexColor("#0F172A"))
        c.drawString(44, h - 58, "Answer Key / เฉลยคำตอบ")

        y_k = h - 92
        for pg in pages_data:
            if y_k < 64:
                c.showPage()
                c.setFont(font_name, 14)
                c.drawString(44, h - 56, "Answer Key / เฉลยคำตอบ (ต่อ)")
                y_k = h - 88
            ans_pairs = ", ".join(f"#{x.get('q_num')}={x.get('answer')}" for x in pg.get("items", []))
            c.setFont(font_name, 10)
            c.setFillColor(colors.HexColor("#1E293B"))
            c.drawString(44, y_k, f"หน้า {pg.get('page_num')}: {ans_pairs[:115]}")
            y_k -= 24

    c.save()
    return buf.getvalue()


def _build_zip_bundle(pdf_bytes: bytes, pages_data: list[dict[str, Any]]) -> bytes:
    """Create a ZIP file containing the rendered PDF and JSON packet metadata."""
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("worksheets_packet.pdf", pdf_bytes)
        zf.writestr("packet_data.json", json.dumps(pages_data, ensure_ascii=False, indent=2).encode("utf-8"))
    return zbuf.getvalue()


def main() -> None:
    """Run the Streamlit worksheet factory interface."""
    st.set_page_config(page_title="Happy Paws Worksheet Factory", layout="wide")
    _init_session_state()

    if _CLONE_ENGINE_IMPORT_ERROR:
        st.warning(f"คำเตือน: โมดูล `clone_engine.py` โหลดไม่สมบูรณ์ ({_CLONE_ENGINE_IMPORT_ERROR}) — ระบบกำลังทำงานในโหมดสำรอง")

    # Sidebar controls
    with st.sidebar:
        st.title("ตั้งค่าระบบและฟอนต์")
        mode_choice = st.radio(
            "เลือกโหมดหลัก",
            options=["โคลนใบงานและแก้ไขแบบเรียลไทม์", "โหมดสร้างมาตรฐาน (Standard Factory)"],
            index=0 if st.session_state["factory_mode"] == "โคลนใบงานและแก้ไขแบบเรียลไทม์" else 1,
        )
        st.session_state["factory_mode"] = mode_choice

        st.markdown("### ผู้ช่วย Gemini")
        api_val = st.text_input(
            "GEMINI_API_KEY",
            value=st.session_state["gemini_api_key"],
            type="password",
            help="ใส่คีย์ Gemini เพื่อถอดแบบใบงาน แก้ไขด้วย Prompt และช่วยตรวจทานโจทย์",
        )
        st.session_state["gemini_api_key"] = api_val.strip()

        model_choice = st.selectbox(
            "โมเดล Gemini",
            options=["auto", "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-4-hydrogen"],
            index=0,
        )
        st.session_state["gemini_model"] = model_choice

        st.markdown("### เลือกฟอนต์แบบเรียลไทม์")
        font_names = list(POPULAR_WORKSHEET_FONTS.keys())
        cur_font_idx = font_names.index(st.session_state["font_choice"]) if st.session_state["font_choice"] in font_names else 0
        selected_font = st.selectbox("ฟอนต์ยอดนิยมสำหรับใบงาน", options=font_names, index=cur_font_idx)
        st.session_state["font_choice"] = selected_font

        uploaded_ttf = st.file_uploader("หรืออัปโหลดฟอนต์ (.ttf) เอง", type=["ttf"])
        if uploaded_ttf is not None:
            ttf_target = UPLOAD_TEMP_DIR / uploaded_ttf.name
            ttf_target.write_bytes(uploaded_ttf.getvalue())
            st.session_state["custom_font_path"] = str(ttf_target)

        st.markdown("### คลังรูปภาพและซิงก์ GitHub")
        uploaded_imgs = st.file_uploader(
            "อัปโหลดรูปภาพประกอบเพิ่มเติม",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
        )
        if uploaded_imgs:
            custom_img_dir = UPLOAD_TEMP_DIR / "user_uploaded_images"
            custom_img_dir.mkdir(parents=True, exist_ok=True)
            for uf in uploaded_imgs:
                (custom_img_dir / uf.name).write_bytes(uf.getvalue())

        with st.expander("ซิงก์รูปภาพและฟอนต์จาก GitHub Repo"):
            gh_repo = st.text_input("GitHub Repo (owner/repo)", value="")
            gh_branch = st.text_input("Branch", value="main")
            gh_token = st.text_input("GitHub Token (ถ้าเป็น Private Repo)", value="", type="password")
            if st.button("ซิงก์ไฟล์จาก GitHub"):
                try:
                    ic, fc = _sync_github_assets_to_temp(gh_repo, gh_branch, gh_token or None)
                    st.success(f"ซิงก์สำเร็จ: รูปภาพ {ic} ไฟล์, ฟอนต์ {fc} ไฟล์")
                except Exception as exc:
                    st.error(f"ซิงก์ไม่สำเร็จ: {exc}")

        cats_map = _scan_local_categories()
        st.session_state["categories_map"] = cats_map
        all_cat_names = list(cats_map.keys())
        prev_sel = [c for c in st.session_state["selected_categories"] if c in all_cat_names] or all_cat_names
        st.session_state["selected_categories"] = st.multiselect(
            "หมวดรูปภาพที่ใช้งาน",
            options=all_cat_names,
            default=prev_sel,
        )

    # Mode 1: Clone & Real-Time Edit
    if st.session_state["factory_mode"] == "โคลนใบงานและแก้ไขแบบเรียลไทม์":
        st.header("โคลนใบงานและแก้ไขแบบเรียลไทม์")
        st.caption("อัปโหลดรูปใบงานต้นฉบับ ถอดชิ้นส่วน สั่งแก้ด้วย Prompt หรือปรับค่าด้วยตนเองพร้อมกรอบไกด์เทียบต้นฉบับ")

        sample_file = st.file_uploader("อัปโหลดรูปใบงานต้นฉบับ", type=["png", "jpg", "jpeg", "webp"])
        c_opt1, c_opt2, c_opt3 = st.columns([1, 1, 1])
        with c_opt1:
            n_pages_clone = st.number_input("จำนวนหน้า (1–100)", min_value=1, max_value=100, value=1, step=1)
        with c_opt2:
            seed_clone = st.number_input("Seed สุ่มชุด", min_value=1, max_value=999999, value=2026, step=1)
        with c_opt3:
            auto_reclone = st.checkbox("ถอดชิ้นส่วนอัตโนมัติเมื่อเปลี่ยนไฟล์", value=True)

        m_col1, m_col2, m_col3 = st.columns(3)
        with m_col1:
            swap_imgs_flag = st.checkbox("สุ่มเปลี่ยนรูปภาพ", value=True)
        with m_col2:
            swap_nums_flag = st.checkbox("สุ่มเปลี่ยนตัวเลข/โจทย์", value=True)
        with m_col3:
            swap_cols_flag = st.checkbox("สุ่มเปลี่ยนสีกรอบ", value=False)

        trigger_clone = st.button("ถอดชิ้นส่วนใบงานตอนนี้", type="primary")

        if sample_file is not None:
            sample_bytes = sample_file.getvalue()
            sample_mime = sample_file.type or "image/png"
            sig = f"{sample_file.name}:{len(sample_bytes)}:{st.session_state['gemini_model']}"

            should_run = trigger_clone or (auto_reclone and sig != st.session_state["last_sample_signature"])
            if should_run:
                with st.spinner("กำลังถอดโครงสร้างชิ้นส่วนใบงานและจัดวางไม่ให้ทับกัน..."):
                    base_tpl = clone_worksheet_exact(
                        image_bytes=sample_bytes,
                        mime_type=sample_mime,
                        gemini_api_key=st.session_state["gemini_api_key"],
                        preferred_model=st.session_state["gemini_model"],
                    )
                    mutated = mutate_cloned_pages(
                        base_tpl=base_tpl,
                        categories_map=st.session_state["categories_map"],
                        selected_categories=st.session_state["selected_categories"],
                        total_pages=int(n_pages_clone),
                        seed=int(seed_clone),
                        swap_images=swap_imgs_flag,
                        swap_numbers=swap_nums_flag,
                        swap_colors=swap_cols_flag,
                    )
                    st.session_state["cloned_pages"] = mutated
                    st.session_state["active_page_idx"] = 0
                    st.session_state["selected_el_idx"] = 0
                    st.session_state["last_sample_signature"] = sig
                    st.session_state["clone_editor_code"] = template_to_editable_code(mutated[0])
                    st.session_state["clone_status_msg"] = f"ถอดสำเร็จ ({base_tpl.analysis_source}) • พบ {len(base_tpl.elements)} ชิ้นส่วน"

            if st.session_state["clone_status_msg"]:
                st.info(st.session_state["clone_status_msg"])

            cloned_pages: list[ClonedPageTemplate] = st.session_state["cloned_pages"]
            if cloned_pages:
                pg_idx = st.selectbox(
                    "เลือกหน้าที่ต้องการแก้ไข/ดูตัวอย่าง",
                    options=list(range(len(cloned_pages))),
                    format_func=lambda i: f"หน้าที่ {i + 1} / {len(cloned_pages)}",
                    index=min(int(st.session_state["active_page_idx"]), len(cloned_pages) - 1),
                )
                st.session_state["active_page_idx"] = int(pg_idx)
                cur_page = cloned_pages[int(pg_idx)]

                # Prompt editor with Gemini
                st.markdown("### สั่งแก้ใบงานด้วย Prompt ผ่าน Gemini")
                p_col1, p_col2 = st.columns([4, 1])
                with p_col1:
                    prompt_instr = st.text_input(
                        "พิมพ์คำสั่งแก้ไขใบงาน",
                        placeholder="เช่น เปลี่ยนโจทย์ทั้งหมดเป็นการลบเลข ขยับกล่องคำตอบลงมาเล็กน้อย และเปลี่ยนสีกรอบเป็นสีน้ำเงิน",
                    )
                with p_col2:
                    st.write("")
                    st.write("")
                    run_prompt_btn = st.button("ให้ Gemini แก้ไข")

                if run_prompt_btn and prompt_instr.strip():
                    avail_names: list[str] = []
                    for cat_imgs in st.session_state["categories_map"].values():
                        for ip in cat_imgs:
                            avail_names.append(ip.stem)
                    with st.spinner("กำลังให้ Gemini ปรับโครงสร้างใบงาน..."):
                        new_pg, p_msg = edit_worksheet_with_gemini_prompt(
                            page=cur_page,
                            instruction_prompt=prompt_instr,
                            api_key=st.session_state["gemini_api_key"],
                            preferred_model=st.session_state["gemini_model"],
                            available_image_names=avail_names,
                        )
                        st.session_state["cloned_pages"][int(pg_idx)] = new_pg
                        st.session_state["clone_editor_code"] = template_to_editable_code(new_pg)
                        st.session_state["prompt_edit_history"].append(f"คำสั่ง: {prompt_instr} -> {p_msg}")
                        cur_page = new_pg
                        st.success(p_msg)

                # Manual element editor + overlay guide + live PDF preview
                left_col, right_col = st.columns([1.05, 1.15])

                with left_col:
                    st.markdown("### แก้ไขชิ้นส่วนแบบแมนนวล (เรียลไทม์)")
                    if cur_page.elements:
                        el_options = list(range(len(cur_page.elements)))
                        sel_idx = st.selectbox(
                            "เลือกชิ้นส่วน",
                            options=el_options,
                            index=min(int(st.session_state["selected_el_idx"]), len(el_options) - 1),
                            format_func=lambda i: f"#{i + 1} [{cur_page.elements[i].el_type}] {cur_page.elements[i].text or cur_page.elements[i].src[0]}",
                        )
                        st.session_state["selected_el_idx"] = int(sel_idx)
                        el_obj = cur_page.elements[int(sel_idx)]

                        type_choices = ["box", "answer_box", "line", "text", "number", "image", "image_group"]
                        t_idx = type_choices.index(el_obj.el_type) if el_obj.el_type in type_choices else 3
                        new_type = st.selectbox("ชนิดชิ้นส่วน", options=type_choices, index=t_idx)
                        new_txt = st.text_input("ข้อความ / โจทย์", value=el_obj.text)
                        new_fsize = st.slider("ขนาดฟอนต์", min_value=8.0, max_value=42.0, value=float(el_obj.font_size), step=0.5)

                        c_xy1, c_xy2 = st.columns(2)
                        with c_xy1:
                            new_x = st.slider("ตำแหน่ง X (0-1000)", min_value=0.0, max_value=980.0, value=float(el_obj.x), step=2.0)
                            new_w = st.slider("ความกว้าง W", min_value=10.0, max_value=980.0, value=float(el_obj.w), step=2.0)
                        with c_xy2:
                            new_y = st.slider("ตำแหน่ง Y (0-1000)", min_value=0.0, max_value=980.0, value=float(el_obj.y), step=2.0)
                            new_h = st.slider("ความสูง H", min_value=10.0, max_value=980.0, value=float(el_obj.h), step=2.0)

                        img_choices: list[tuple[str, str | None]] = [("bear", None), ("cat", None), ("dog", None), ("bunny", None)]
                        for cat_imgs in st.session_state["categories_map"].values():
                            for ip in cat_imgs:
                                img_choices.append((ip.stem, str(ip)))
                        img_labels = [x[0] for x in img_choices]
                        cur_img_lbl = el_obj.src[0] if el_obj.src and el_obj.src[0] in img_labels else "bear"
                        picked_img_lbl = st.selectbox("เลือกรูปภาพประกอบ", options=img_labels, index=img_labels.index(cur_img_lbl))
                        picked_src = img_choices[img_labels.index(picked_img_lbl)]
                        new_cnt = st.number_input("จำนวนภาพในกลุ่ม (count)", min_value=1, max_value=30, value=int(el_obj.count), step=1)

                        edited_pg = edit_cloned_element(
                            page=cur_page,
                            element_index=int(sel_idx),
                            new_el_type=new_type,
                            new_text=new_txt,
                            new_count=int(new_cnt),
                            new_font_size=float(new_fsize),
                            new_x=float(new_x),
                            new_y=float(new_y),
                            new_w=float(new_w),
                            new_h=float(new_h),
                            new_src=picked_src,
                        )
                        st.session_state["cloned_pages"][int(pg_idx)] = edited_pg
                        cur_page = edited_pg

                    st.markdown("### กรอบพิกัดเทียบกับภาพต้นฉบับ")
                    overlay_png = render_overlay_guide_png(sample_bytes, cur_page, selected_idx=int(st.session_state["selected_el_idx"]))
                    st.image(overlay_png, caption="กรอบสีแดง = ชิ้นส่วนที่เลือก, กรอบสีน้ำเงิน = ชิ้นส่วนอื่น", use_container_width=True)

                with right_col:
                    st.markdown("### ตัวอย่างหน้า PDF แบบเรียลไทม์")
                    custom_fp = st.session_state.get("custom_font_path")
                    pdf_now = render_cloned_pdf(
                        pages=[cur_page],
                        font_choice=st.session_state["font_choice"],
                        custom_font_path=custom_fp,
                    )
                    prev_imgs = _pdf_bytes_to_preview_images(pdf_now, max_pages=1)
                    if prev_imgs:
                        st.image(prev_imgs[0], caption=f"พรีวิวหน้า {int(pg_idx) + 1} • ฟอนต์: {st.session_state['font_choice']}", use_container_width=True)

                    full_pdf = render_cloned_pdf(
                        pages=st.session_state["cloned_pages"],
                        font_choice=st.session_state["font_choice"],
                        custom_font_path=custom_fp,
                    )
                    st.download_button(
                        label=f"ดาวน์โหลดไฟล์ PDF ทั้งหมด ({len(st.session_state['cloned_pages'])} หน้า)",
                        data=full_pdf,
                        file_name="cloned_worksheets.pdf",
                        mime="application/pdf",
                        type="primary",
                    )

                with st.expander("แก้ไขโค้ด JSON ของหน้านี้โดยตรง"):
                    code_input = st.text_area(
                        "JSON Layout",
                        value=template_to_editable_code(cur_page),
                        height=240,
                    )
                    if st.button("นำโค้ด JSON ไปใช้"):
                        applied_pg, apply_msg = apply_editable_code_to_template(cur_page, code_input)
                        st.session_state["cloned_pages"][int(pg_idx)] = applied_pg
                        st.success(apply_msg)

    # Mode 2: Standard Factory
    else:
        st.header("โหมดสร้างมาตรฐาน (Standard Factory)")
        st.caption("ออกแบบและตรวจทานโจทย์ตามระดับชั้น ความยาก หัวข้อ และฟอนต์เดียวกับหน้าโคลน พร้อมสลับรูปแบบหลากหลาย")

        s1, s2, s3 = st.columns(3)
        with s1:
            grade_sel = st.selectbox(
                "ระดับชั้น",
                options=["ป.1 (Grade 1)", "ป.2 (Grade 2)", "ป.3 (Grade 3)", "ป.4 (Grade 4)", "ป.5 (Grade 5)", "ป.6 (Grade 6)"],
                index=0,
            )
        with s2:
            subject_sel = st.selectbox("กลุ่มสาระ / วิชา", options=["คณิตศาสตร์ (Math)"], index=0)
        with s3:
            diff_sel = st.selectbox("ระดับความยาก", options=["ง่าย (Easy)", "ปานกลาง (Medium)", "ท้าทาย / ยาก (Hard)"], index=1)

        topic_options = [
            "การนับและการเปรียบเทียบจำนวน",
            "การบวกจำนวน",
            "การลบจำนวน",
            "การคูณและการจัดกลุ่ม",
            "แบบรูปและความสัมพันธ์",
        ]
        selected_topics = st.multiselect("เลือกหัวข้อ (เลือกเพียงหัวข้อเดียวระบบก็สลับรูปแบบให้หลากหลาย)", options=topic_options, default=["การบวกจำนวน"])

        sc1, sc2, sc3 = st.columns(3)
        with sc1:
            std_pages_cnt = st.number_input("จำนวนหน้า (1–25)", min_value=1, max_value=25, value=6, step=1)
        with sc2:
            std_seed = st.number_input("Seed", min_value=1, max_value=999999, value=101, step=1)
        with sc3:
            use_gemini_std = st.checkbox("ให้ Gemini ช่วยออกแบบและตรวจทานโจทย์", value=bool(st.session_state["gemini_api_key"]))

        include_key_flag = st.checkbox("แนบหน้าเฉลย (Answer Key) ท้ายไฟล์ PDF", value=True)

        if st.button("สร้างชุดใบงานมาตรฐาน", type="primary"):
            avail_img_names: list[str] = []
            for cat_imgs in st.session_state["categories_map"].values():
                for ip in cat_imgs:
                    avail_img_names.append(ip.stem)

            with st.spinner("กำลังสร้างและตรวจสอบชุดใบงาน..."):
                gen_pages: list[dict[str, Any]] | None = None
                gen_msg = ""
                if use_gemini_std:
                    gen_pages, gen_msg = generate_and_verify_standard_packets_with_gemini(
                        grade_level=grade_sel,
                        subject=subject_sel,
                        difficulty=diff_sel,
                        topic_labels=selected_topics,
                        total_pages=int(std_pages_cnt),
                        seed=int(std_seed),
                        api_key=st.session_state["gemini_api_key"],
                        preferred_model=st.session_state["gemini_model"],
                        available_image_names=avail_img_names,
                    )
                if not gen_pages:
                    fb_pages, fb_msg = _build_local_standard_pages(
                        grade_level=grade_sel,
                        subject=subject_sel,
                        difficulty=diff_sel,
                        topic_labels=selected_topics,
                        total_pages=int(std_pages_cnt),
                        seed=int(std_seed),
                        categories_map=st.session_state["categories_map"],
                        selected_categories=st.session_state["selected_categories"],
                    )
                    gen_pages = fb_pages
                    gen_msg = f"{gen_msg} -> {fb_msg}" if gen_msg else fb_msg

                pdf_bytes = _render_standard_pdf(
                    pages_data=gen_pages,
                    font_choice=st.session_state["font_choice"],
                    custom_font_path=st.session_state.get("custom_font_path"),
                    include_answer_key=include_key_flag,
                )
                st.session_state["standard_pages"] = gen_pages
                st.session_state["standard_note"] = gen_msg
                st.session_state["standard_pdf_bytes"] = pdf_bytes

        if st.session_state["standard_note"]:
            st.info(st.session_state["standard_note"])

        if st.session_state["standard_pdf_bytes"]:
            prevs = _pdf_bytes_to_preview_images(st.session_state["standard_pdf_bytes"], max_pages=4)
            if prevs:
                p_cols = st.columns(min(2, len(prevs)))
                for i, pim in enumerate(prevs):
                    with p_cols[i % len(p_cols)]:
                        st.image(pim, caption=f"ตัวอย่างหน้าที่ {i + 1}", use_container_width=True)

            dl1, dl2 = st.columns(2)
            with dl1:
                st.download_button(
                    label="ดาวน์โหลดไฟล์ PDF ชุดมาตรฐาน",
                    data=st.session_state["standard_pdf_bytes"],
                    file_name="standard_worksheets.pdf",
                    mime="application/pdf",
                    type="primary",
                )
            with dl2:
                zip_bytes = _build_zip_bundle(st.session_state["standard_pdf_bytes"], st.session_state["standard_pages"])
                st.download_button(
                    label="ดาวน์โหลดแพ็กเกจ ZIP (PDF + JSON)",
                    data=zip_bytes,
                    file_name="standard_worksheets_bundle.zip",
                    mime="application/zip",
                )


if __name__ == "__main__":
    main()
