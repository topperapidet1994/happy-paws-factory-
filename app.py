import inspect
import json
import math
import os
import re
import tempfile
import urllib.request
from pathlib import Path

import streamlit as st

from clone_engine import (
    ClonedPageTemplate,
    clone_worksheet_exact,
    mutate_cloned_pages,
    render_cloned_pdf,
)
from worksheet_generator import (
    DIFFICULTY_PROFILES,
    FRAME_OPTIONS,
    GRADE_LEVELS,
    WorksheetConfig,
    apply_real_patch_to_pages,
    build_tpt_listing_kit,
    build_zip_bundle,
    discover_available_fonts,
    generate_packet_data,
    get_topics_for_grade,
    rebind_page_to_categories,
    render_pdf_from_pages,
    render_square_cover_png,
    scan_categorized_images,
    select_4_preview_pages,
)

try:
    import fitz  # PyMuPDF
except Exception:
    fitz = None


st.set_page_config(
    page_title="Happy Paws Learning — Worksheet Factory",
    page_icon="🐾",
    layout="wide",
)

UPLOAD_TEMP_DIR = Path(tempfile.gettempdir()) / "happy_paws_uploads"
UPLOAD_TEMP_DIR.mkdir(parents=True, exist_ok=True)


def _github_raw_url(repo: str, branch: str, rel_path: str) -> str:
    clean_rel = rel_path.lstrip("/").replace("\\", "/")
    return f"https://raw.githubusercontent.com/{repo}/{branch}/{clean_rel}"


def _sync_github_assets_to_temp(repo: str, branch: str, token: str | None) -> tuple[int, int]:
    api_url = f"https://api.github.com/repos/{repo}/git/trees/{branch}?recursive=1"
    headers = {"User-Agent": "HappyPawsStreamlitApp"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(api_url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    img_count = 0
    font_count = 0
    for node in data.get("tree", []):
        if node.get("type") != "blob":
            continue
        p_str = node.get("path", "")
        lower_p = p_str.lower()
        is_asset_img = any(lower_p.startswith(pref) for pref in ("assets/", "images/")) and lower_p.endswith(
            (".png", ".jpg", ".jpeg", ".webp")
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
    try:
        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return os.environ.get(key, default)


def _build_safe_config(**kwargs) -> WorksheetConfig:
    valid_keys = set(inspect.signature(WorksheetConfig).parameters.keys())
    filtered = {k: v for k, v in kwargs.items() if k in valid_keys}
    cfg_obj = WorksheetConfig(**filtered)
    for k, v in kwargs.items():
        if hasattr(cfg_obj, k):
            setattr(cfg_obj, k, v)
    return cfg_obj


st.title("🐾 Happy Paws Learning — Worksheet Factory")
st.caption('8.5" x 11" US Letter • โคลนต้นฉบับ 100% ก่อน แล้วค่อยกดสลับภาพ/โจทย์/ขยายสูงสุด 100 หน้า')

with st.sidebar:
    st.header("เลือกโหมดการทำงาน")
    work_mode = st.radio(
        "เส้นทางสร้างใบงาน",
        [
            "1. โคลนใบงานต้นฉบับ 100% (Clone & Mutate)",
            "2. สร้างตามระบบมาตรฐาน (Standard Factory)",
        ],
        index=0,
    )

    st.divider()
    st.header("Gemini API Key (สำหรับโคลนพิกัด 100%)")
    secret_gemini_key = _get_secret("GEMINI_API_KEY", "")
    user_gemini_key = st.text_input("GEMINI_API_KEY", value="", type="password")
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
            except Exception as e:
                st.warning(f"ซิงก์ GitHub ไม่สำเร็จ: {e}")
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
        "หมวดรูปภาพโจทย์สำหรับสลับภาพทีหลัง",
        all_cats,
        default=all_cats,
    )

    avail_fonts = discover_available_fonts(extra_font_path=custom_font_path)
    font_names = ["Auto (Default)"] + list(avail_fonts.keys())
    font_choice = st.selectbox("ฟอนต์ (.ttf)", font_names, index=0)


# ===========================================================================
# MODE 1: CLONE 100% FIRST -> THEN MUTATE IMAGES / NUMBERS / 1-100 PAGES
# ===========================================================================
if work_mode.startswith("1."):
    st.subheader("🎯 ขั้นที่ 1: โคลนใบงานต้นฉบับให้เหมือน 100% ก่อน")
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
            1. กดปุ่ม **"📋 โคลนใบงานนี้ 100% (เทียบซ้าย-ขวา)"** เพื่อดูผลลัพธ์ที่ถอดตำแหน่ง กรอบ ข้อความ ตัวเลข และภาพออกมาเหมือนต้นฉบับทุกจุด
            2. เมื่อดูพรีวิวแล้วว่าเหมือนต้นฉบับจริง ค่อยกดปุ่มด้านล่างเพื่อ **เปลี่ยนรูปภาพ / เปลี่ยนตัวเลข / เปลี่ยนสี** และขยายสร้างเป็น **1–100 หน้า**
            """
        )
        clone_btn = st.button(
            "📋 โคลนใบงานนี้ 100% (เทียบซ้าย-ขวา)",
            type="primary",
            use_container_width=True,
            disabled=(sample_file is None),
        )

    if clone_btn and sample_file is not None:
        with st.spinner("กำลังถอดพิกัดตำแหน่งและองค์ประกอบ 100% จากต้นฉบับ..."):
            base_tpl = clone_worksheet_exact(
                image_bytes=sample_file.getvalue(),
                mime_type=sample_file.type or "image/png",
                gemini_api_key=active_gemini_key,
            )
            st.session_state["cloned_base_tpl"] = base_tpl
            st.session_state["cloned_pages"] = [base_tpl]
            st.session_state["cloned_orig_bytes"] = sample_file.getvalue()

    base_tpl: ClonedPageTemplate | None = st.session_state.get("cloned_base_tpl")
    cloned_pages: list[ClonedPageTemplate] | None = st.session_state.get("cloned_pages")

    if base_tpl is not None and cloned_pages:
        st.success(f"สถานะ: **{base_tpl.analysis_source}** • ถอดองค์ประกอบได้ **{len(base_tpl.elements)} ชิ้น**")

        # แสดงเทียบซ้าย (ต้นฉบับ) - ขวา (หน้าที่โคลนออกมา) ทันที
        first_pdf = render_cloned_pdf([cloned_pages[0]], font_choice=font_choice, custom_font_path=custom_font_path)
        first_pngs = _render_pdf_to_png_bytes_list(first_pdf, zoom=1.35, page_indices=[0])

        cmp_l, cmp_r = st.columns(2)
        with cmp_l:
            st.markdown("#### ต้นฉบับ (Original)")
            if st.session_state.get("cloned_orig_bytes"):
                st.image(st.session_state["cloned_orig_bytes"], use_container_width=True)
        with cmp_r:
            st.markdown("#### ผลลัพธ์ที่ระบบโคลนออกมา (หน้า 1)")
            if first_pngs:
                st.image(first_pngs[0][1], use_container_width=True)
            else:
                st.info("กดดาวน์โหลด PDF ด้านล่างเพื่อเปิดดูผลลัพธ์ครับ")

        st.divider()
        st.subheader("🔄 ขั้นที่ 2: พอเหมือน 100% แล้ว ค่อยกดเปลี่ยนภาพ / โจทย์ / ขยายสูงสุด 100 หน้า")

        m1, m2, m3, m4 = st.columns(4)
        with m1:
            mut_pages = st.slider("จำนวนหน้าที่ต้องการ (1–100 หน้า)", min_value=1, max_value=100, value=len(cloned_pages), key="mut_pages")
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
            if st.button("↩️ รีเซ็ตกลับเป็นต้นฉบับ 100%", use_container_width=True):
                st.session_state["cloned_pages"] = [base_tpl]
                st.rerun()

        full_cloned_pdf = render_cloned_pdf(cloned_pages, font_choice=font_choice, custom_font_path=custom_font_path)
        st.download_button(
            f"📥 ดาวน์โหลด PDF ทั้งชุด ({len(cloned_pages)} หน้า)",
            data=full_cloned_pdf,
            file_name=f"cloned_worksheet_{len(cloned_pages)}pages_seed_{mut_seed}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )

        # พรีวิวแบบแบ่งหน้า (สูงสุด 100 หน้า)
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
    )

    if "std_pages_data" not in st.session_state or st.session_state.get("std_last_cfg_key") != cfg_key:
        st.session_state["std_pages_data"] = generate_packet_data(cfg, categories_map)
        st.session_state["std_last_cfg_key"] = cfg_key

    pages_data = st.session_state["std_pages_data"]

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
    preview_pdf = render_pdf_from_pages(pages_data, cfg, custom_font_path=custom_font_path, page_subset=preview_page_nums, include_answer_key=False)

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
        st.download_button("📄 ดาวน์โหลด PDF ทั้งชุด", data=full_pdf, file_name=f"math_worksheet_seed_{seed}.pdf", mime="application/pdf", use_container_width=True)
    with d2:
        st.download_button("👀 พรีวิว TpT 4 หน้า (PDF)", data=preview_pdf, file_name=f"tpt_4_page_preview_seed_{seed}.pdf", mime="application/pdf", use_container_width=True)
    with d3:
        st.download_button("🖼️ ดาวน์โหลดปก 1:1 (PNG)", data=cover_png, file_name="cover_1x1_square.png", mime="image/png", use_container_width=True)
    with d4:
        st.download_button("📦 ดาวน์โหลด ZIP แพ็กเกจ TpT", data=zip_bytes, file_name=f"happy_paws_bundle_seed_{seed}.zip", mime="application/zip", use_container_width=True)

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
