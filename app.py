"""Main Streamlit application for Happy Paws Learning Worksheet Factory."""

import inspect
import json
import math
import os
import re
import tempfile
import urllib.request
from pathlib import Path

import streamlit as st

try:
    from clone_engine import (
        ClonedPageTemplate,
        POPULAR_WORKSHEET_FONTS,
        apply_editable_code_to_template,
        clone_worksheet_exact,
        edit_cloned_element,
        edit_worksheet_with_gemini_prompt,
        mutate_cloned_pages,
        render_cloned_pdf,
        render_overlay_guide_png,
        template_to_editable_code,
    )
    _CLONE_ENGINE_IMPORT_ERROR = ""
except Exception as _ce_err:
    _CLONE_ENGINE_IMPORT_ERROR = f"{type(_ce_err).__name__}: {_ce_err}"
    ClonedPageTemplate = object  # type: ignore[misc,assignment]
    POPULAR_WORKSHEET_FONTS = {}

    def apply_editable_code_to_template(*args, **kwargs):
        """Fallback when clone_engine is unavailable or missing helper functions."""
        return args[0], f"ไม่สามารถโหลดฟังก์ชันจาก clone_engine.py ได้ ({_CLONE_ENGINE_IMPORT_ERROR})"

    def clone_worksheet_exact(
        image_bytes: bytes,
        mime_type: str = "image/png",
        gemini_api_key: str = "",
        preferred_model: str = "auto",
    ):
        """Fallback when clone_engine is unavailable so the app still runs and shows the import error."""
        from dataclasses import dataclass, field
        from PIL import Image
        import io

        @dataclass
        class _FallbackEl:
            el_type: str = "text"
            x: float = 80.0
            y: float = 80.0
            w: float = 400.0
            h: float = 40.0
            text: str = ""
            num_val: int | None = None
            count: int = 1
            font_size: float = 13.0
            bold: bool = False
            align: str = "left"
            stroke_hex: str = "#0F172A"
            fill_hex: str = ""
            dashed: bool = False
            src: tuple[str, str | None] = ("bear", None)
            crop_bytes: bytes | None = None

        @dataclass
        class _FallbackTpl:
            width_px: int = 800
            height_px: int = 1000
            title: str = "Fallback Worksheet"
            border_stroke_hex: str = "#0F172A"
            elements: list[_FallbackEl] = field(default_factory=list)
            analysis_source: str = "Import Fallback"
            diagnostic_msg: str = ""

        try:
            im = Image.open(io.BytesIO(image_bytes))
            iw, ih = im.size
        except Exception:
            iw, ih = 800, 1000

        return _FallbackTpl(
            width_px=iw,
            height_px=ih,
            elements=[_FallbackEl(text="ตรวจสอบไฟล์ clone_engine.py บน GitHub", x=80.0, y=100.0, w=700.0, h=40.0)],
            analysis_source="Import Fallback (clone_engine error)",
            diagnostic_msg=_CLONE_ENGINE_IMPORT_ERROR,
        )

    def edit_cloned_element(*args, **kwargs):
        """Fallback when clone_engine is unavailable."""
        return args[0]

    def edit_worksheet_with_gemini_prompt(*args, **kwargs):
        """Fallback when clone_engine is unavailable."""
        return args[0], f"ไม่สามารถเรียก Gemini ได้ ({_CLONE_ENGINE_IMPORT_ERROR})"

    def mutate_cloned_pages(*args, **kwargs):
        """Fallback when clone_engine is unavailable."""
        return []

    def render_cloned_pdf(*args, **kwargs) -> bytes:
        """Fallback when clone_engine is unavailable."""
        return b""

    def render_overlay_guide_png(*args, **kwargs) -> bytes:
        """Fallback when clone_engine is unavailable."""
        return b""

    def template_to_editable_code(*args, **kwargs) -> str:
        """Fallback when clone_engine is unavailable."""
        return "{}"


try:
    from clone_engine import generate_and_verify_standard_packets_with_gemini
except Exception:
    import urllib.error
    import urllib.request

    def generate_and_verify_standard_packets_with_gemini(
        grade_level: str,
        subject: str,
        difficulty: str,
        topic_labels: list[str],
        total_pages: int,
        seed: int,
        api_key: str,
        preferred_model: str = "auto",
        available_image_names: list[str] | None = None,
    ):
        """Standalone Gemini helper fallback when clone_engine.py has not been updated yet."""
        if not api_key or not api_key.strip():
            return None, "ยังไม่ได้ใส่ GEMINI_API_KEY จึงใช้ตัวสร้างโจทย์มาตรฐานในเครื่อง"

        page_cap = max(1, min(12, int(total_pages)))
        img_hint = ", ".join((available_image_names or [])[:25]) or "bear, cat, dog, bunny"
        topics_str = ", ".join(topic_labels) if topic_labels else "Counting and Addition"
        prompt = (
            f"Create {page_cap} varied worksheet pages for Grade: {grade_level}, Subject: {subject}, "
            f"Difficulty: {difficulty}, Topics: {topics_str}, Seed: {seed}, Images: {img_hint}. "
            "Vary activity presentation even for a single topic and verify answers. "
            'Return ONLY JSON: {"summary":"...","pages":[{"title":"...","instruction":"...","format_kind":"...","items":[{"prompt":"...","answer":"...","count":3,"num_a":3,"num_b":2}]}]}'
        )
        models = (
            ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash"]
            if not preferred_model or preferred_model == "auto"
            else [preferred_model, "gemini-3.5-flash-lite", "gemini-3.8-flash"]
        )
        last_err = ""
        for m_id in models:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{m_id}:generateContent?key={api_key.strip()}"
            payload = {
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseMimeType": "application/json", "temperature": 0.25},
            }
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            try:
                with urllib.request.urlopen(req, timeout=35) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                cands = body.get("candidates") or []
                if cands:
                    parts = (cands[0].get("content") or {}).get("parts") or []
                    txt = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
                    if txt.startswith("```"):
                        txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt, flags=re.IGNORECASE | re.DOTALL)
                    parsed = json.loads(txt)
                    if isinstance(parsed, dict) and isinstance(parsed.get("pages"), list):
                        return parsed["pages"][:page_cap], f"OK ({m_id}): {parsed.get('summary', 'ตรวจทานแล้ว')}"
            except Exception as exc:
                last_err = f"{m_id}: {str(exc)[:90]}"
        return None, f"เรียก Gemini ไม่สำเร็จ ({last_err or 'fallback'})"
    (
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
    )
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


def _save_uploaded_files(uploaded_files, subdir: str) -> list[Path]:
    """Persist uploaded files to a temporary subdirectory and return their paths."""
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
    zoom: float = 1.25,
    page_indices: list[int] | None = None,
) -> list[tuple[int, bytes]]:
    """Render selected PDF page indices into PNG byte tuples using PyMuPDF."""
    if not fitz or not pdf_bytes:
        return []
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    out: list[tuple[int, bytes]] = []
    mat = fitz.Matrix(zoom, zoom)
    total = len(doc)
    indices = page_indices if page_indices is not None else list(range(total))
    for idx in indices:
        if 0 <= idx < total:
            pix = doc[idx].get_pixmap(matrix=mat, alpha=False)
            out.append((idx + 1, pix.tobytes("png")))
    doc.close()
    return out


def _get_secret(key: str, default: str = "") -> str:
    """Retrieve a secret value from Streamlit secrets or environment variables."""
    try:
        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return os.environ.get(key, default)


def _build_safe_config(**kwargs) -> WorksheetConfig:
    """Instantiate WorksheetConfig safely ignoring unknown keyword arguments."""
    valid_keys = set(inspect.signature(WorksheetConfig).parameters.keys())
    filtered = {k: v for k, v in kwargs.items() if k in valid_keys}
    cfg_obj = WorksheetConfig(**filtered)
    for k, v in kwargs.items():
        if hasattr(cfg_obj, k):
            setattr(cfg_obj, k, v)
    return cfg_obj


st.title("🐾 Happy Paws Learning — Worksheet Factory")
st.caption('8.5" x 11" US Letter • ถอดองค์ประกอบแก้ไขได้ทั้งข้อความ ตัวเลข และรูปภาพ • สร้างได้สูงสุด 100 หน้า')

with st.sidebar:
    st.header("เลือกโหมดการทำงาน")
    work_mode = st.radio(
        "เส้นทางสร้างใบงาน",
        [
            "1. โคลนใบงานต้นฉบับ & แก้ไขรายชิ้น (Clone & Edit)",
            "2. สร้างตามระบบมาตรฐาน (Standard Factory)",
        ],
        index=0,
    )

    st.divider()
    st.header("Gemini API Key (สำหรับถอดโครงสร้างจากภาพ)")
    secret_gemini_key = _get_secret("GEMINI_API_KEY", "")
    user_gemini_key = st.text_input("GEMINI_API_KEY", value="", type="password")
    gemini_model_choice = st.selectbox(
        "โมเดล Gemini",
        ["auto", "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-4-hydrogen"],
        index=0,
    )
    active_gemini_key = (user_gemini_key or secret_gemini_key).strip()
    if active_gemini_key:
        st.caption("✅ เชื่อมต่อ GEMINI_API_KEY แล้ว")
    else:
        st.caption("⚠️ ยังไม่ได้ใส่ GEMINI_API_KEY (กรอกด้านบนหรือตั้งใน Secrets)")

    st.divider()
    st.header("คลังรูปภาพโจทย์ & ฟอนต์ (.ttf)")
    uploaded_imgs = st.file_uploader(
        "อัปโหลดรูปภาพโจทย์เพิ่มเติม",
        type=["png", "jpg", "jpeg", "webp"],
        accept_multiple_files=True,
    )
    uploaded_fonts = st.file_uploader(
        "อัปโหลดฟอนต์เพิ่มเติม (.ttf)",
        type=["ttf"],
        accept_multiple_files=True,
    )

    extra_cat_dirs: dict[str, Path] = {}
    saved_user_imgs = _save_uploaded_files(uploaded_imgs, "custom_images")
    if saved_user_imgs:
        extra_cat_dirs["Uploaded Images"] = UPLOAD_TEMP_DIR / "custom_images"

    saved_user_fonts = _save_uploaded_files(uploaded_fonts, "custom_fonts")
    custom_font_path: Path | None = saved_user_fonts[0] if saved_user_fonts else None

    gh_repo = _get_secret("GITHUB_REPO", "")
    gh_branch = _get_secret("GITHUB_BRANCH", "main")
    gh_token = _get_secret("GITHUB_TOKEN", "")
    if gh_repo:
        if st.button("🔄 ซิงก์รูปภาพ & ฟอนต์จาก GitHub"):
            try:
                ic, fc = _sync_github_assets_to_temp(gh_repo, gh_branch, gh_token or None)
                st.success(f"ซิงก์สำเร็จ: รูปภาพ {ic} ไฟล์, ฟอนต์ {fc} ไฟล์")
            except Exception as exc:
                st.warning(f"ซิงก์ GitHub ไม่สำเร็จ: {exc}")
        gh_sync_root = UPLOAD_TEMP_DIR / "github_sync"
        if (gh_sync_root / "assets").exists():
            extra_cat_dirs["GitHub Assets"] = gh_sync_root / "assets"
        if (gh_sync_root / "fonts").exists():
            for fp in (gh_sync_root / "fonts").rglob("*.ttf"):
                if custom_font_path is None:
                    custom_font_path = fp

    categories_map = scan_categorized_images(extra_category_dirs=extra_cat_dirs or None)
    all_cats = list(categories_map.keys())
    selected_categories = st.multiselect(
        "หมวดรูปภาพโจทย์สำหรับสลับภาพ",
        all_cats,
        default=all_cats,
    )
    active_pool_count = sum(len(categories_map.get(c, [])) for c in selected_categories)
    st.caption(
        f"หมวดที่เลือก: {len(selected_categories)} หมวด • รูปในหมวดที่เลือก: {active_pool_count} ไฟล์"
    )

    avail_fonts = discover_available_fonts(extra_font_path=custom_font_path)
    popular_font_names = list(POPULAR_WORKSHEET_FONTS.keys())
    font_names = ["Auto (Default)"] + popular_font_names + [
        f for f in avail_fonts.keys() if f not in popular_font_names
    ]
    font_choice = st.selectbox("เลือกฟอนต์ใบงาน (Dropdown)", font_names, index=0, key="global_font_dropdown")
    if custom_font_path is None and font_choice in POPULAR_WORKSHEET_FONTS:
        from clone_engine import ensure_popular_font

        custom_font_path = ensure_popular_font(font_choice)


# ===========================================================================
# MODE 1: CLONE & DIRECT ELEMENT EDITING -> THEN MUTATE / 1-100 PAGES
# ===========================================================================
if work_mode.startswith("1."):
    st.subheader("🎯 ขั้นที่ 1: โคลนใบงานและแยกชิ้นส่วนให้แก้ไขได้จริง")
    font_choice = st.selectbox(
        "🔤 เลือกฟอนต์สำหรับใบงานนี้ (Dropdown)",
        font_names,
        index=font_names.index(font_choice) if font_choice in font_names else 0,
        key="clone_mode_font_dropdown",
    )
    col_u1, col_u2 = st.columns([1, 1.2])
    with col_u1:
        sample_file = st.file_uploader(
            "อัปโหลดภาพใบงานต้นฉบับ (PNG / JPG)",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=False,
            key="clone_uploader",
        )
        if sample_file is not None:
            st.image(sample_file.getvalue(), caption="ภาพต้นฉบับที่อัปโหลด", use_container_width=True)

    with col_u2:
        st.markdown(
            """
            **ขั้นตอนการทำงาน:**
            1. กดปุ่ม **"📋 ถอดชิ้นส่วนและโคลนใบงาน"** เพื่อแยกองค์ประกอบออกเป็นชิ้นส่วนที่แก้ไขได้ (ข้อความ ตัวเลข โจทย์ และรูปภาพ)
            2. สั่งแก้ด้วย **Prompt ผ่าน Gemini**, แก้ไขแบบแมนนวล หรือแก้โค้ด JSON แล้วดูผลแบบเรียลไทม์
            3. เมื่อพอใจแล้ว ค่อยกดปุ่มสุ่มเปลี่ยนทั้งชุดหรือขยายสร้างเป็น **1–100 หน้า**
            """
        )
        clone_btn = st.button(
            "📋 ถอดชิ้นส่วนและโคลนใบงาน",
            type="primary",
            use_container_width=True,
            disabled=(sample_file is None),
        )

    if clone_btn and sample_file is not None:
        with st.spinner("กำลังเรียก Gemini ถอดองค์ประกอบจากภาพต้นฉบับ..."):
            base_tpl = clone_worksheet_exact(
                image_bytes=sample_file.getvalue(),
                mime_type=sample_file.type or "image/png",
                gemini_api_key=active_gemini_key,
                preferred_model=gemini_model_choice,
            )
            st.session_state["cloned_base_tpl"] = base_tpl
            st.session_state["cloned_pages"] = [base_tpl]
            st.session_state["cloned_orig_bytes"] = sample_file.getvalue()
            st.session_state["cloned_code_text"] = template_to_editable_code(base_tpl)
            st.session_state["live_edit_sync_ver"] = st.session_state.get("live_edit_sync_ver", 0) + 1

    base_tpl: ClonedPageTemplate | None = st.session_state.get("cloned_base_tpl")
    cloned_pages: list[ClonedPageTemplate] | None = st.session_state.get("cloned_pages")

    if base_tpl is not None and cloned_pages:
        src_lbl = str(getattr(base_tpl, "analysis_source", "Local Fallback") or "Local Fallback")
        diag_lbl = str(getattr(base_tpl, "diagnostic_msg", "") or "")
        if "Gemini Vision" in src_lbl:
            st.success(f"สถานะ: **{src_lbl}** • แปลงเป็นโค้ดโครงสร้างได้ **{len(base_tpl.elements)} ชิ้น**")
        else:
            st.warning(
                f"สถานะ: **{src_lbl}** • แปลงเป็นโค้ดโครงสร้างได้ **{len(base_tpl.elements)} ชิ้น**\n\n"
                f"รายละเอียด Gemini: `{diag_lbl}`"
            )

        pool_imgs = []
        for c_name in selected_categories:
            pool_imgs.extend(categories_map.get(c_name, []))
        img_choices = {p.stem: (p.stem, str(p)) for p in pool_imgs}
        if not img_choices:
            img_choices = {"bear": ("bear", None), "cat": ("cat", None), "dog": ("dog", None)}

        if "cloned_code_text" not in st.session_state:
            st.session_state["cloned_code_text"] = template_to_editable_code(cloned_pages[0])

        with st.expander("✨ สั่งแก้ใบงานด้วย Prompt ผ่าน Gemini (พิมพ์สั่งเป็นภาษาไทยหรืออังกฤษ)", expanded=True):
            st.caption(
                'ตัวอย่างคำสั่ง: "เปลี่ยนโจทย์บวกทั้งหมดเป็นโจทย์ลบหลักเดียว" • '
                '"เปลี่ยนสีกรอบเป็น #2563EB" • "ขยับช่องคำตอบไปทางขวาอีก 20"'
            )
            ai_edit_prompt = st.text_area(
                "พิมพ์สิ่งที่ต้องการให้ Gemini แก้ไขบนใบงานนี้",
                placeholder="เช่น เปลี่ยนโจทย์ทั้งหมดเป็นการลบเลขหลักเดียว หรือ เปลี่ยนหัวข้อเป็น Subtraction Practice",
                height=85,
                key="gemini_prompt_editor_input",
            )
            if st.button("🪄 ให้ Gemini แก้ไขตามคำสั่งทันที", type="primary", use_container_width=True):
                with st.spinner("กำลังให้ Gemini ปรับโครงสร้างใบงานตามคำสั่ง..."):
                    ai_updated_tpl, ai_msg = edit_worksheet_with_gemini_prompt(
                        page=cloned_pages[0],
                        instruction_prompt=ai_edit_prompt,
                        api_key=active_gemini_key,
                        preferred_model=gemini_model_choice,
                        available_image_names=list(img_choices.keys()),
                    )
                    st.session_state["cloned_base_tpl"] = ai_updated_tpl
                    st.session_state["cloned_pages"] = [ai_updated_tpl]
                    st.session_state["cloned_code_text"] = template_to_editable_code(ai_updated_tpl)
                    st.session_state["live_edit_sync_ver"] = int(st.session_state.get("live_edit_sync_ver", 0)) + 1
                    st.info(ai_msg)
                    st.rerun()

        sel_pg_num = st.number_input(
            "เลือกหน้าที่ต้องการแก้ไข",
            min_value=1,
            max_value=len(cloned_pages),
            value=1,
            key="edit_target_page_num",
        )
        pg_idx = int(sel_pg_num) - 1
        target_page_obj = cloned_pages[pg_idx]
        el_options = list(range(len(target_page_obj.elements)))

        def _fmt_el(i: int) -> str:
            """Format element dropdown labels for quick identification."""
            e = target_page_obj.elements[i]
            preview_txt = e.text or (str(e.num_val) if e.num_val is not None else (e.src[0] if e.src else ""))
            return f"#{i + 1} [{e.el_type}] ({e.x:.0f},{e.y:.0f}) — {preview_txt[:24]}"

        sync_ver = int(st.session_state.get("live_edit_sync_ver", 0))

        with st.expander("✋ แก้ไขแบบแมนนวลเข้าใจง่าย (เห็นผลทันที)", expanded=True):
            chosen_el_idx = st.selectbox(
                "เลือกชิ้นส่วนที่ต้องการแก้",
                el_options,
                format_func=_fmt_el,
                key=f"chosen_el_idx_{pg_idx}",
            )
            cur_el = target_page_obj.elements[chosen_el_idx]
            el_ver_key = f"el_loaded_token_{pg_idx}_{chosen_el_idx}_{sync_ver}"
            if st.session_state.get("active_el_token") != el_ver_key:
                st.session_state["active_el_token"] = el_ver_key
                st.session_state["rt_el_type"] = cur_el.el_type
                st.session_state["rt_el_text"] = cur_el.text
                st.session_state["rt_el_num"] = int(cur_el.num_val) if cur_el.num_val is not None else 0
                st.session_state["rt_el_cnt"] = int(cur_el.count)
                st.session_state["rt_el_fsize"] = float(cur_el.font_size)
                st.session_state["rt_el_x"] = float(cur_el.x)
                st.session_state["rt_el_y"] = float(cur_el.y)
                st.session_state["rt_el_w"] = float(cur_el.w)
                st.session_state["rt_el_h"] = float(cur_el.h)
                cur_k = (
                    cur_el.src[0]
                    if (cur_el.src and cur_el.src[0] in img_choices)
                    else next(iter(img_choices.keys()))
                )
                st.session_state["rt_el_img"] = cur_k

            def _push_live_change():
                """Apply widget changes immediately to the active cloned page in session state."""
                p_cur = st.session_state["cloned_pages"][pg_idx]
                img_key_val = st.session_state.get("rt_el_img")
                chosen_src_tuple = img_choices.get(img_key_val) if img_key_val else None
                updated_p = edit_cloned_element(
                    p_cur,
                    int(chosen_el_idx),
                    new_el_type=st.session_state.get("rt_el_type"),
                    new_text=st.session_state.get("rt_el_text"),
                    new_num_val=int(st.session_state.get("rt_el_num", 0)),
                    new_count=int(st.session_state.get("rt_el_cnt", 1)),
                    new_font_size=float(st.session_state.get("rt_el_fsize", 12.0)),
                    new_x=float(st.session_state.get("rt_el_x", p_cur.elements[chosen_el_idx].x)),
                    new_y=float(st.session_state.get("rt_el_y", p_cur.elements[chosen_el_idx].y)),
                    new_w=float(st.session_state.get("rt_el_w", p_cur.elements[chosen_el_idx].w)),
                    new_h=float(st.session_state.get("rt_el_h", p_cur.elements[chosen_el_idx].h)),
                    new_src=chosen_src_tuple if st.session_state.get("rt_el_type") in ("image", "image_group") else None,
                )
                st.session_state["cloned_pages"][pg_idx] = updated_p
                if pg_idx == 0:
                    st.session_state["cloned_base_tpl"] = updated_p
                    st.session_state["cloned_code_text"] = template_to_editable_code(updated_p)

            c_ed1, c_ed2, c_ed3 = st.columns(3)
            with c_ed1:
                st.text_input("ข้อความ / โจทย์ / ตัวเลข", key="rt_el_text", on_change=_push_live_change)
                st.number_input("ค่าตัวเลข", min_value=-50, max_value=100, key="rt_el_num", on_change=_push_live_change)
            with c_ed2:
                st.number_input("ขนาดตัวอักษร", min_value=7.0, max_value=42.0, step=0.5, key="rt_el_fsize", on_change=_push_live_change)
                st.selectbox(
                    "ประเภทชิ้นส่วน",
                    ["text", "number", "box", "answer_box", "line", "image", "image_group"],
                    key="rt_el_type",
                    on_change=_push_live_change,
                )
            with c_ed3:
                st.selectbox(
                    "เลือกรูปภาพ (จากหมวดที่เลือก)",
                    list(img_choices.keys()),
                    key="rt_el_img",
                    on_change=_push_live_change,
                )
                st.number_input("จำนวนรูปในกลุ่ม", min_value=1, max_value=25, key="rt_el_cnt", on_change=_push_live_change)

            st.caption("ขยับตำแหน่งและขนาดชิ้นส่วน (0–1000)")
            g1, g2, g3, g4 = st.columns(4)
            with g1:
                st.number_input("ซ้าย-ขวา (X)", min_value=0.0, max_value=1000.0, step=5.0, key="rt_el_x", on_change=_push_live_change)
            with g2:
                st.number_input("บน-ล่าง (Y)", min_value=0.0, max_value=1000.0, step=5.0, key="rt_el_y", on_change=_push_live_change)
            with g3:
                st.number_input("ความกว้าง", min_value=4.0, max_value=1000.0, step=5.0, key="rt_el_w", on_change=_push_live_change)
            with g4:
                st.number_input("ความสูง", min_value=4.0, max_value=1000.0, step=5.0, key="rt_el_h", on_change=_push_live_change)

            b_add, b_del = st.columns(2)
            with b_add:
                if st.button("➕ เพิ่มชิ้นส่วนใหม่บนหน้านี้", use_container_width=True):
                    from clone_engine import CloneElement

                    p_cur = st.session_state["cloned_pages"][pg_idx]
                    p_cur.elements.append(
                        CloneElement(
                            el_type="text",
                            x=100.0,
                            y=100.0,
                            w=180.0,
                            h=36.0,
                            text="New Item",
                            font_size=13.0,
                            bold=True,
                            align="left",
                            src=next(iter(img_choices.values())),
                        )
                    )
                    st.session_state["cloned_pages"][pg_idx] = p_cur
                    st.session_state["live_edit_sync_ver"] = sync_ver + 1
                    st.rerun()
            with b_del:
                if st.button("🗑️ ลบชิ้นส่วนที่เลือก", use_container_width=True) and len(target_page_obj.elements) > 1:
                    p_cur = st.session_state["cloned_pages"][pg_idx]
                    p_cur.elements.pop(int(chosen_el_idx))
                    st.session_state["cloned_pages"][pg_idx] = p_cur
                    st.session_state["live_edit_sync_ver"] = sync_ver + 1
                    st.rerun()

            if st.button("📐 จัดเรียงอัตโนมัติ (ห้ามทับกันเด็ดขาด)", use_container_width=True):
                from clone_engine import enforce_non_overlapping_layout

                p_cur = st.session_state["cloned_pages"][pg_idx]
                p_cur.elements = enforce_non_overlapping_layout(p_cur.elements)
                st.session_state["cloned_pages"][pg_idx] = p_cur
                if pg_idx == 0:
                    st.session_state["cloned_base_tpl"] = p_cur
                    st.session_state["cloned_code_text"] = template_to_editable_code(p_cur)
                st.session_state["live_edit_sync_ver"] = sync_ver + 1
                st.rerun()

        with st.expander("💻 โค้ดโครงสร้างใบงานขั้นสูง (JSON)", expanded=False):
            st.caption(f"ชื่อรูปในหมวดที่เลือก ({len(img_choices)} รูป): {', '.join(list(img_choices.keys())[:25])}")
            edited_code_str = st.text_area(
                "แก้ไขโค้ดโครงสร้างใบงาน (JSON)",
                value=st.session_state["cloned_code_text"],
                height=240,
                key="cloned_code_editor_widget",
            )
            c_run1, c_run2 = st.columns([2, 1])
            with c_run1:
                if st.button("▶️ รันโค้ดและอัปเดตใบงานทันที", type="primary", use_container_width=True):
                    updated_base, status_msg = apply_editable_code_to_template(
                        base_tpl,
                        edited_code_str,
                        img_choices,
                    )
                    st.session_state["cloned_base_tpl"] = updated_base
                    st.session_state["cloned_pages"] = [updated_base]
                    st.session_state["cloned_code_text"] = template_to_editable_code(updated_base)
                    st.success(status_msg)
                    st.rerun()
            with c_run2:
                if st.button("🔄 ซิงก์โค้ดจากชิ้นส่วนปัจจุบัน", use_container_width=True):
                    st.session_state["cloned_code_text"] = template_to_editable_code(cloned_pages[0])
                    st.rerun()

        first_pdf = render_cloned_pdf(
            [cloned_pages[pg_idx]],
            font_choice=font_choice,
            custom_font_path=custom_font_path,
        )
        first_pngs = _render_pdf_to_png_bytes_list(first_pdf, zoom=1.35, page_indices=[0])

        cmp_l, cmp_r = st.columns(2)
        with cmp_l:
            st.markdown("#### ต้นฉบับ & กรอบพิกัดชิ้นส่วน (0–1000)")
            if st.session_state.get("cloned_orig_bytes"):
                guide_png = render_overlay_guide_png(
                    st.session_state["cloned_orig_bytes"],
                    target_page_obj,
                    selected_idx=int(chosen_el_idx) if el_options else 0,
                )
                st.image(guide_png, use_container_width=True)
        with cmp_r:
            st.markdown(f"#### ผลลัพธ์จริงแบบเรียลไทม์ (หน้า {int(sel_pg_num)})")
            if first_pngs:
                st.image(first_pngs[0][1], use_container_width=True)
            else:
                st.info("กดดาวน์โหลด PDF ด้านล่างเพื่อเปิดดูผลลัพธ์ครับ")

        st.divider()
        st.subheader("🔄 ขั้นที่ 2: สุ่มเปลี่ยนรูปภาพ / ตัวเลข / สี และขยายสร้างสูงสุด 100 หน้า")

        m1, m2, m3, m4 = st.columns(4)
        with m1:
            mut_pages = st.slider(
                "จำนวนหน้าที่ต้องการ (1–100 หน้า)",
                min_value=1,
                max_value=100,
                value=len(cloned_pages),
                key="mut_pages",
            )
        with m2:
            mut_seed = st.number_input("Seed สุ่มใหม่", min_value=1, max_value=999999, value=2026, key="mut_seed")
        with m3:
            do_swap_imgs = st.checkbox("เปลี่ยนรูปภาพใหม่จากคลัง", value=True, key="do_swap_imgs")
        with m4:
            do_swap_nums = st.checkbox("สุ่มตัวเลขโจทย์ใหม่", value=True, key="do_swap_nums")
            do_swap_cols = st.checkbox("เปลี่ยนโทนสีกรอบใหม่", value=False, key="do_swap_cols")

        b_apply, b_reset = st.columns([2, 1])
        with b_apply:
            if st.button("✨ นำการเปลี่ยนแปลงไปใช้ & สร้างชุดใหม่ตามพิกัดเดิม", type="primary", use_container_width=True):
                new_pages = mutate_cloned_pages(
                    base_tpl=base_tpl,
                    categories_map=categories_map,
                    selected_categories=selected_categories,
                    total_pages=int(mut_pages),
                    seed=int(mut_seed),
                    swap_images=bool(do_swap_imgs),
                    swap_numbers=bool(do_swap_nums),
                    swap_colors=bool(do_swap_cols),
                )
                st.session_state["cloned_pages"] = new_pages
                st.rerun()
        with b_reset:
            if st.button("↩️ รีเซ็ตกลับเป็นต้นฉบับที่ถอดได้", use_container_width=True):
                st.session_state["cloned_pages"] = [base_tpl]
                st.session_state["cloned_code_text"] = template_to_editable_code(base_tpl)
                st.rerun()

        full_cloned_pdf = render_cloned_pdf(cloned_pages, font_choice=font_choice, custom_font_path=custom_font_path)
        st.download_button(
            f"📥 ดาวน์โหลด PDF ทั้งชุด ({len(cloned_pages)} หน้า)",
            data=full_cloned_pdf,
            file_name=f"cloned_worksheet_{len(cloned_pages)}pages_seed_{mut_seed}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )

        total_p = len(cloned_pages)
        per_batch = 12
        n_batches = max(1, math.ceil(total_p / per_batch))
        batch_i = st.selectbox(
            f"เลือกช่วงหน้าพรีวิว (ทั้งหมด {total_p} หน้า)",
            list(range(n_batches)),
            format_func=lambda b: f"หน้า {b * per_batch + 1} – {min((b + 1) * per_batch, total_p)}",
            key="clone_batch_sel",
        )
        batch_imgs = _render_pdf_to_png_bytes_list(
            full_cloned_pdf,
            zoom=1.15,
            page_indices=list(range(batch_i * per_batch, min(total_p, (batch_i + 1) * per_batch))),
        )
        if batch_imgs:
            grid_cols = st.columns(3)
            for idx_b, (pg_num, png_b) in enumerate(batch_imgs):
                with grid_cols[idx_b % 3]:
                    st.image(png_b, caption=f"หน้า {pg_num}", use_container_width=True)


# ===========================================================================
# MODE 2: STANDARD FACTORY
# ===========================================================================
else:
    st.subheader("📚 โหมดสร้างใบงานมาตรฐาน (Standard Factory)")
    font_choice = st.selectbox(
        "🔤 เลือกฟอนต์ใบงาน (ใช้ชุดเดียวกับโหมดอัปโหลดภาพ)",
        font_names,
        index=font_names.index(font_choice) if font_choice in font_names else 0,
        key="std_mode_font_dropdown",
    )
    if custom_font_path is None and font_choice in POPULAR_WORKSHEET_FONTS:
        from clone_engine import ensure_popular_font

        custom_font_path = ensure_popular_font(font_choice)

    with st.sidebar:
        st.divider()
        st.header("ตั้งค่าใบงานตามระบบ")
        grade_level = st.selectbox("ระดับชั้น (Grade Level)", list(GRADE_LEVELS.keys()), index=1)
        subject = st.selectbox("วิชา (Subject)", ["Math"], index=0)
        grade_topic_map = get_topics_for_grade(grade_level)

        topic_mode_ui = st.radio(
            "โหมดเลือกหัวข้อ",
            ["ใช้ทุกหัวข้อในระดับชั้น (All 30)", "เลือกผสมหลายหัวข้อ (Mix Topics)", "เลือกหัวข้อเดียว (Single Topic)"],
            index=0,
        )
        all_t_keys = list(grade_topic_map.keys())
        if topic_mode_ui == "เลือกหัวข้อเดียว (Single Topic)":
            single_t = st.selectbox("เลือกหัวข้อ", all_t_keys, format_func=lambda k: grade_topic_map[k][0])
            selected_topics = [single_t]
        elif topic_mode_ui == "เลือกผสมหลายหัวข้อ (Mix Topics)":
            selected_topics = st.multiselect(
                "เลือกหัวข้อที่ต้องการผสม",
                all_t_keys,
                default=all_t_keys[:6],
                format_func=lambda k: grade_topic_map[k][0],
            )
            if not selected_topics:
                selected_topics = all_t_keys
        else:
            selected_topics = all_t_keys

        frame_style = st.selectbox("สไตล์กรอบ (Frame Style)", list(FRAME_OPTIONS.keys()), index=0)
        difficulty = st.selectbox("ระดับความยาก (Difficulty)", list(DIFFICULTY_PROFILES.keys()), index=1)
        total_pages = st.slider("จำนวนหน้าใบงาน (สูงสุด 100 หน้า)", min_value=1, max_value=100, value=25)
        seed = st.number_input("Seed (สุ่มโจทย์ซ้ำได้)", min_value=1, max_value=999999, value=2026)
        topic_order_mode = st.selectbox("การเรียงลำดับหน้า", ["Varied Every Page", "Grouped by Topic"], index=0)
        include_answer_key = st.checkbox("รวมหน้าเฉลย (Answer Key Overlay)", value=True)
        use_gemini_std_assist = st.checkbox(
            "🤖 ให้ Gemini ช่วยออกแบบ ตรวจทาน และสร้างความหลากหลายของโจทย์",
            value=True,
            key="use_gemini_std_assist",
        )

    creative_formats = [
        "picture_counting_grid",
        "missing_number_puzzle",
        "compare_and_circle",
        "number_bond_challenge",
        "word_clue_solve",
        "true_false_check",
    ]

    def _enrich_pages_for_variety_and_grade(raw_pages: list, cfg_obj: WorksheetConfig) -> list:
        """Ensure grade/difficulty alignment and varied creative formats even when 1 topic is selected."""
        single_topic_mode = len(cfg_obj.selected_topics) == 1
        diff_key = str(cfg_obj.difficulty or "").lower()
        grade_key = str(cfg_obj.grade_level or "")

        diff_mult = 1.0
        if "easy" in diff_key or "ง่าย" in diff_key:
            diff_mult = 0.7
        elif "hard" in diff_key or "ยาก" in diff_key or "challenge" in diff_key:
            diff_mult = 1.45

        grade_scale = 1.0
        if "K" in grade_key or "อนุบาล" in grade_key:
            grade_scale = 0.6
        elif "2" in grade_key or "ป.2" in grade_key:
            grade_scale = 1.35
        elif "3" in grade_key or "ป.3" in grade_key:
            grade_scale = 1.75

        style_titles = {
            "picture_counting_grid": "นับภาพและเติมคำตอบ",
            "missing_number_puzzle": "เติมตัวเลขที่หายไป",
            "compare_and_circle": "เปรียบเทียบและเลือกคำตอบที่ถูก",
            "number_bond_challenge": "ความสัมพันธ์ของตัวเลข",
            "word_clue_solve": "โจทย์คำใบ้คิดวิเคราะห์",
            "true_false_check": "ตรวจทานถูกหรือผิดและแก้ให้ถูก",
        }

        for p_idx, pg in enumerate(raw_pages):
            fmt = creative_formats[(p_idx + int(cfg_obj.seed)) % len(creative_formats)]
            if single_topic_mode:
                pg.format_kind = fmt
                base_title = pg.title.split(" — ")[0]
                pg.title = f"{base_title} — {style_titles.get(fmt, 'กิจกรรมสร้างสรรค์')}"

            for item in getattr(pg, "items", []) or []:
                for attr in ("num_a", "num_b", "count", "answer_val", "target_val"):
                    if hasattr(item, attr):
                        val = getattr(item, attr)
                        if isinstance(val, (int, float)) and not isinstance(val, bool):
                            scaled = max(1, int(round(float(val) * diff_mult * grade_scale)))
                            if attr == "count":
                                scaled = max(1, min(15, scaled))
                            setattr(item, attr, scaled)

        return raw_pages

    cfg = _build_safe_config(
        grade_level=grade_level,
        subject=subject,
        difficulty=difficulty,
        selected_topics=selected_topics,
        selected_categories=selected_categories,
        total_pages=total_pages,
        seed=int(seed),
        topic_order_mode=topic_order_mode,
        include_answer_key=include_answer_key,
        frame_style=frame_style,
        font_choice=font_choice,
    )

    cfg_key = (
        cfg.grade_level,
        cfg.difficulty,
        tuple(cfg.selected_topics),
        tuple(cfg.selected_categories),
        cfg.total_pages,
        cfg.seed,
        cfg.topic_order_mode,
        bool(use_gemini_std_assist),
    )

    if "std_pages_data" not in st.session_state or st.session_state.get("std_last_cfg_key") != cfg_key:
        generated = generate_packet_data(cfg, categories_map)
        generated = _enrich_pages_for_variety_and_grade(generated, cfg)
        gemini_note = ""
        if use_gemini_std_assist and active_gemini_key:
            topic_names = [grade_topic_map[k][0] for k in selected_topics if k in grade_topic_map]
            img_names = [p.stem for c in selected_categories for p in categories_map.get(c, [])]
            ai_pages, ai_status = generate_and_verify_standard_packets_with_gemini(
                grade_level=grade_level,
                subject=subject,
                difficulty=difficulty,
                topic_labels=topic_names,
                total_pages=min(total_pages, 12),
                seed=int(seed),
                api_key=active_gemini_key,
                preferred_model=gemini_model_choice,
                available_image_names=img_names,
            )
            gemini_note = ai_status
            if ai_pages:
                for idx_a, a_pg in enumerate(ai_pages):
                    if idx_a < len(generated):
                        generated[idx_a].title = a_pg.get("title", generated[idx_a].title)
                        generated[idx_a].instruction = a_pg.get("instruction", generated[idx_a].instruction)
                        generated[idx_a].format_kind = a_pg.get("format_kind", generated[idx_a].format_kind)
                        for i_s, s_item in enumerate(getattr(generated[idx_a], "items", []) or []):
                            if i_s < len(a_pg.get("items", [])):
                                ai_it = a_pg["items"][i_s]
                                if hasattr(s_item, "prompt") and ai_it.get("prompt"):
                                    s_item.prompt = ai_it["prompt"]
                                if hasattr(s_item, "answer") and ai_it.get("answer"):
                                    s_item.answer = ai_it["answer"]
                                if hasattr(s_item, "count") and ai_it.get("count") is not None:
                                    s_item.count = int(ai_it["count"])
                                if hasattr(s_item, "num_a") and ai_it.get("num_a") is not None:
                                    s_item.num_a = int(ai_it["num_a"])
                                if hasattr(s_item, "num_b") and ai_it.get("num_b") is not None:
                                    s_item.num_b = int(ai_it["num_b"])

        st.session_state["std_pages_data"] = generated
        st.session_state["std_last_cfg_key"] = cfg_key
        st.session_state["std_gemini_note"] = gemini_note

    pages_data = st.session_state["std_pages_data"]
    if st.session_state.get("std_gemini_note"):
        st.caption(f"🤖 สถานะผู้ช่วย Gemini: {st.session_state['std_gemini_note']}")

    col_a1, col_a2, col_a3 = st.columns([1, 1, 2])
    with col_a1:
        if st.button("🎲 สร้างชุดโจทย์ใหม่ทั้งหมด", use_container_width=True):
            cfg.seed = int(seed) + 1
            st.session_state["std_pages_data"] = generate_packet_data(cfg, categories_map)
            st.rerun()
    with col_a2:
        if st.button("🖼️ เปลี่ยนภาพโจทย์ทั้งชุดตามหมวดที่เลือก", use_container_width=True):
            st.session_state["std_pages_data"] = [
                rebind_page_to_categories(p, categories_map, selected_categories, seed_salt=int(seed))
                for p in pages_data
            ]
            st.rerun()
    with col_a3:
        with st.expander("✏️ แก้ไขเฉพาะหน้าหรือรายข้อแบบเรียลไทม์"):
            p_target = st.number_input("หน้า", min_value=1, max_value=len(pages_data), value=1)
            i_target = st.number_input("ข้อที่", min_value=1, max_value=20, value=1)
            act_choice = st.selectbox(
                "การแก้ไข",
                [
                    "สุ่มรูปภาพข้อนี้ใหม่ (Change Picture)",
                    "แก้ตัวเลขข้อนี้ (Update Numbers)",
                    "เปลี่ยนหัวข้อหน้านี้ (Title)",
                    "เปลี่ยนคำสั่งหน้านี้ (Instruction)",
                    "สุ่มหน้านี้ใหม่ทั้งหมด (Regenerate Page)",
                ],
            )
            txt_in = st.text_input("ข้อความหัวข้อ/คำสั่งใหม่", value="")
            n1_in = st.number_input("ตัวเลข A / จำนวน", min_value=1, max_value=25, value=5)
            n2_in = st.number_input("ตัวเลข B / ตัวลบ", min_value=1, max_value=25, value=2)
            if st.button("ใช้การแก้ไขนี้"):
                patched, msg = apply_real_patch_to_pages(
                    pages_data,
                    int(p_target),
                    int(i_target),
                    act_choice,
                    txt_in,
                    int(n1_in),
                    int(n2_in),
                    cfg,
                    categories_map,
                )
                st.session_state["std_pages_data"] = patched
                st.success(msg)
                st.rerun()

    full_pdf = render_pdf_from_pages(pages_data, cfg, custom_font_path=custom_font_path, include_answer_key=include_answer_key)
    ws_only_pdf = render_pdf_from_pages(pages_data, cfg, custom_font_path=custom_font_path, include_answer_key=False)
    preview_page_nums = select_4_preview_pages(pages_data)
    preview_pdf = render_pdf_from_pages(
        pages_data,
        cfg,
        custom_font_path=custom_font_path,
        page_subset=preview_page_nums,
        include_answer_key=False,
    )

    cover_first_3 = _render_pdf_to_png_bytes_list(ws_only_pdf, zoom=1.0, page_indices=[0, 1, 2])
    cover_png = render_square_cover_png(cfg, pages_data, [b for _, b in cover_first_3], categories_map, size_px=1200)

    preview_pngs: list[tuple[int, bytes]] = []
    if fitz:
        doc_full = fitz.open(stream=ws_only_pdf, filetype="pdf")
        for p_num in preview_page_nums:
            if 1 <= p_num <= len(doc_full):
                pix = doc_full[p_num - 1].get_pixmap(matrix=fitz.Matrix(1.3, 1.3), alpha=False)
                preview_pngs.append((p_num, pix.tobytes("png")))
        doc_full.close()

    listing_kit = build_tpt_listing_kit(cfg, pages_data)
    zip_bytes = build_zip_bundle(full_pdf, preview_pdf, cover_png, preview_pngs, listing_kit, int(seed))

    st.subheader(f"📥 ดาวน์โหลดไฟล์ทั้งหมด ({len(pages_data)} หน้าใบงาน)")
    d1, d2, d3, d4 = st.columns(4)
    with d1:
        st.download_button(
            "📄 ดาวน์โหลด PDF ทั้งชุด",
            data=full_pdf,
            file_name=f"math_worksheet_seed_{seed}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )
    with d2:
        st.download_button(
            "👀 พรีวิว TpT 4 หน้า (PDF)",
            data=preview_pdf,
            file_name=f"tpt_4_page_preview_seed_{seed}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )
    with d3:
        st.download_button(
            "🖼️ ดาวน์โหลดปก 1:1 (PNG)",
            data=cover_png,
            file_name="cover_1x1_square.png",
            mime="image/png",
            use_container_width=True,
        )
    with d4:
        st.download_button(
            "📦 ดาวน์โหลด ZIP แพ็กเกจ TpT",
            data=zip_bytes,
            file_name=f"happy_paws_bundle_seed_{seed}.zip",
            mime="application/zip",
            use_container_width=True,
        )

    tab1, tab2, tab3, tab4 = st.tabs(
        ["🎨 ปก 1:1 & พรีวิว 4 หน้า", "📄 พรีวิวทุกหน้า & เฉลย (แบ่งหน้าดูง่าย)", "📋 สรุปรายละเอียดรายหน้า", "🛍️ ข้อมูลลงขาย TpT"]
    )
    with tab1:
        c_left, c_right = st.columns([1, 1.4])
        with c_left:
            st.markdown("### หน้าปก 1:1 (1200x1200 px)")
            st.image(cover_png, use_container_width=True)
        with c_right:
            st.markdown("### พรีวิว 4 หน้าสำหรับ TpT")
            if preview_pngs:
                p_cols = st.columns(2)
                for idx, (p_num, p_bytes) in enumerate(preview_pngs):
                    with p_cols[idx % 2]:
                        st.image(p_bytes, caption=f"หน้า {p_num}", use_container_width=True)
            else:
                st.info(f"หน้าพรีวิวที่เลือก: {preview_page_nums}")

    with tab2:
        total_pdf_pages = len(pages_data) * (2 if include_answer_key else 1)
        per_batch = 12
        num_batches = max(1, math.ceil(total_pdf_pages / per_batch))
        batch_idx = st.selectbox(
            f"เลือกช่วงหน้าพรีวิว (ทั้งหมด {total_pdf_pages} หน้า)",
            list(range(num_batches)),
            format_func=lambda b: f"หน้า {b * per_batch + 1} – {min((b + 1) * per_batch, total_pdf_pages)}",
        )
        rendered_batch = _render_pdf_to_png_bytes_list(
            full_pdf,
            zoom=1.15,
            page_indices=list(range(batch_idx * per_batch, min(total_pdf_pages, (batch_idx + 1) * per_batch))),
        )
        if rendered_batch:
            view_cols = st.columns(3)
            for col_i, (pdf_pg_num, png_b) in enumerate(rendered_batch):
                lbl = f"ใบงาน หน้า {pdf_pg_num}" if pdf_pg_num <= len(pages_data) else f"เฉลย หน้า {pdf_pg_num - len(pages_data)}"
                with view_cols[col_i % 3]:
                    st.image(png_b, caption=lbl, use_container_width=True)
        else:
            st.info("ดาวน์โหลดไฟล์ PDF เพื่อเปิดดูครบทุกหน้าครับ")

    with tab3:
        for p in pages_data:
            st.write(f"**หน้า {p.page_num}:** {p.title} — *{p.format_kind}* ({len(p.items)} ข้อ)")

    with tab4:
        st.text_input("TpT Title", value=listing_kit["title"])
        st.text_area("TpT Tags", value=listing_kit["tags"], height=80)
        st.text_area("TpT Description", value=listing_kit["description"], height=260)
