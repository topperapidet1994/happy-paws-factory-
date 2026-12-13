import inspect
import json
import os
import re
import tempfile
import urllib.request
from pathlib import Path

import streamlit as st

from reference_layout import ReferenceLayoutSpec, analyze_reference_image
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
    """ซิงก์ไฟล์ภาพและฟอนต์ .ttf จาก GitHub Repo ลงโฟลเดอร์ชั่วคราว"""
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


def _render_pdf_to_png_bytes_list(pdf_bytes: bytes, zoom: float = 1.4) -> list[bytes]:
    if not fitz or not pdf_bytes:
        return []
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    out: list[bytes] = []
    mat = fitz.Matrix(zoom, zoom)
    for page in doc:
        pix = page.get_pixmap(matrix=mat, alpha=False)
        out.append(pix.tobytes("png"))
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


def _safe_generate_packet_data(cfg, categories_map, ref_spec=None):
    sig = inspect.signature(generate_packet_data)
    params = sig.parameters
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    kwargs = {}
    if "ref_spec" in params or has_var_kw:
        kwargs["ref_spec"] = ref_spec
    return generate_packet_data(cfg, categories_map, **kwargs)


def _safe_apply_patch(pages, page_num, item_num, action_type, custom_text, num_a, num_b, cfg, categories_map, ref_spec=None):
    sig = inspect.signature(apply_real_patch_to_pages)
    params = sig.parameters
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    kwargs = {}
    if "ref_spec" in params or has_var_kw:
        kwargs["ref_spec"] = ref_spec
    return apply_real_patch_to_pages(
        pages,
        page_num,
        item_num,
        action_type,
        custom_text,
        num_a,
        num_b,
        cfg,
        categories_map,
        **kwargs,
    )


st.title("🐾 Happy Paws Learning — No Prep Math Worksheet Factory")
st.caption(
    '8.5" x 11" US Letter • อัปโหลดภาพตัวอย่างเพื่อยึดตำแหน่งเดิม เปลี่ยนเฉพาะภาพโจทย์และกรอบ • '
    "ปก 1:1 + พรีวิว TpT 4 หน้า + เฉลยครบชุด"
)

# ---------------------------------------------------------------------------
# Sidebar: Grade, Topics, Frame, Reference Layout, Assets & Fonts
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("1. ระดับชั้น & หัวข้อ (Cascading)")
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

    st.divider()
    st.header("2. รูปแบบกรอบ & การตั้งค่าชุด")
    frame_style = st.selectbox("สไตล์กรอบ (Frame Style)", list(FRAME_OPTIONS.keys()), index=0)
    difficulty = st.selectbox("ระดับความยาก (Difficulty)", list(DIFFICULTY_PROFILES.keys()), index=1)
    total_pages = st.slider("จำนวนหน้าใบงาน (Worksheet Pages)", min_value=1, max_value=30, value=25)
    seed = st.number_input("Seed (สุ่มโจทย์ซ้ำได้)", min_value=1, max_value=999999, value=2026)
    topic_order_mode = st.selectbox("การเรียงลำดับหน้า", ["Varied Every Page", "Grouped by Topic"], index=0)
    include_answer_key = st.checkbox("รวมหน้าเฉลย (Answer Key Overlay)", value=True)

    st.divider()
    st.header("3. ภาพตัวอย่าง (Reference Layout)")
    use_ref_layout = st.checkbox(
        "ยึดตำแหน่งและสัดส่วนจากภาพตัวอย่าง (เปลี่ยนเฉพาะภาพโจทย์ & กรอบ)",
        value=False,
    )
    follow_ref_palette = st.checkbox(
        "ดึงโทนสีกรอบจากภาพตัวอย่างด้วย",
        value=False,
        disabled=not use_ref_layout,
    )
    ref_upload = st.file_uploader(
        "อัปโหลดภาพตัวอย่างใบงาน (PNG / JPG)",
        type=["png", "jpg", "jpeg", "webp"],
        accept_multiple_files=False,
    )

    ref_spec: ReferenceLayoutSpec | None = None
    if ref_upload is not None:
        ref_bytes = ref_upload.getvalue()
        ref_spec = analyze_reference_image(ref_bytes)
        st.image(
            ref_bytes,
            caption=(
                f"ภาพตัวอย่าง ({ref_spec.width_px}x{ref_spec.height_px}, "
                f"กริด {ref_spec.suggested_rows}x{ref_spec.suggested_cols}, คำตอบ {ref_spec.answer_zone})"
            ),
            use_container_width=True,
        )

    st.divider()
    st.header("4. รูปภาพโจทย์ & ฟอนต์ (.ttf)")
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
        "หมวดรูปภาพโจทย์ (ปล่อยว่าง = ใช้ทุกหมวด)",
        all_cats,
        default=all_cats,
    )

    avail_fonts = discover_available_fonts(extra_font_path=custom_font_path)
    font_names = ["Auto (Default)"] + list(avail_fonts.keys())
    font_choice = st.selectbox("ฟอนต์หัวข้อ (.ttf)", font_names, index=0)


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
    use_reference_layout=bool(use_ref_layout and ref_spec is not None),
    follow_reference_palette=bool(follow_ref_palette),
)

cfg_key = (
    cfg.grade_level,
    cfg.difficulty,
    tuple(cfg.selected_topics),
    tuple(cfg.selected_categories),
    cfg.total_pages,
    cfg.seed,
    cfg.topic_order_mode,
    getattr(cfg, "use_reference_layout", False),
    getattr(cfg, "follow_reference_palette", False),
    ref_spec.aspect_ratio if ref_spec else None,
)

if "pages_data" not in st.session_state or st.session_state.get("last_cfg_key") != cfg_key:
    st.session_state["pages_data"] = _safe_generate_packet_data(cfg, categories_map, ref_spec=ref_spec)
    st.session_state["last_cfg_key"] = cfg_key

pages_data = st.session_state["pages_data"]

# ---------------------------------------------------------------------------
# Action Bar: Regenerate All / Rebind Images / Patch Single Page or Item
# ---------------------------------------------------------------------------
col_a1, col_a2, col_a3 = st.columns([1, 1, 2])
with col_a1:
    if st.button("🎲 สร้างชุดโจทย์ใหม่ทั้งหมด", use_container_width=True):
        cfg.seed = int(seed) + 1
        st.session_state["pages_data"] = _safe_generate_packet_data(cfg, categories_map, ref_spec=ref_spec)
        st.rerun()

with col_a2:
    if st.button("🖼️ เปลี่ยนภาพโจทย์ทั้งชุดตามหมวดที่เลือก", use_container_width=True):
        st.session_state["pages_data"] = [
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
            patched, msg = _safe_apply_patch(
                pages_data,
                int(p_target),
                int(i_target),
                act_choice,
                txt_in,
                int(n1_in),
                int(n2_in),
                cfg,
                categories_map,
                ref_spec=ref_spec,
            )
            st.session_state["pages_data"] = patched
            st.success(msg)
            st.rerun()

# ---------------------------------------------------------------------------
# Render Full PDF, Preview PDF, Cover 1:1, and 4-Page TpT Previews
# ---------------------------------------------------------------------------
full_pdf = render_pdf_from_pages(
    pages_data,
    cfg,
    custom_font_path=custom_font_path,
    include_answer_key=include_answer_key,
)
ws_only_pdf = render_pdf_from_pages(
    pages_data,
    cfg,
    custom_font_path=custom_font_path,
    include_answer_key=False,
)
preview_page_nums = select_4_preview_pages(pages_data)
preview_pdf = render_pdf_from_pages(
    pages_data,
    cfg,
    custom_font_path=custom_font_path,
    page_subset=preview_page_nums,
    include_answer_key=False,
)

ws_png_list = _render_pdf_to_png_bytes_list(ws_only_pdf, zoom=1.2)
cover_png = render_square_cover_png(cfg, pages_data, ws_png_list, categories_map, size_px=1200)

preview_pngs: list[tuple[int, bytes]] = []
if fitz:
    doc_full = fitz.open(stream=ws_only_pdf, filetype="pdf")
    for p_num in preview_page_nums:
        if 1 <= p_num <= len(doc_full):
            pix = doc_full[p_num - 1].get_pixmap(matrix=fitz.Matrix(1.4, 1.4), alpha=False)
            preview_pngs.append((p_num, pix.tobytes("png")))
    doc_full.close()

listing_kit = build_tpt_listing_kit(cfg, pages_data)
zip_bytes = build_zip_bundle(full_pdf, preview_pdf, cover_png, preview_pngs, listing_kit, int(seed))

# ---------------------------------------------------------------------------
# Download Buttons
# ---------------------------------------------------------------------------
st.subheader("📥 ดาวน์โหลดไฟล์ทั้งหมด")
d1, d2, d3, d4 = st.columns(4)
with d1:
    st.download_button(
        "📄 ดาวน์โหลด PDF ทั้งชุด",
        data=full_pdf,
        file_name=f"no_prep_printable_math_worksheet_8.5x11_seed_{seed}.pdf",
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
        file_name="cover_1x1_square_no_prep_printable.png",
        mime="image/png",
        use_container_width=True,
    )
with d4:
    st.download_button(
        "📦 ดาวน์โหลด ZIP แพ็กเกจ TpT",
        data=zip_bytes,
        file_name=f"happy_paws_tpt_bundle_seed_{seed}.zip",
        mime="application/zip",
        use_container_width=True,
    )

# ---------------------------------------------------------------------------
# Visual Tabs: Cover 1:1, 4-Page Preview, All Pages & Answer Key, TpT SEO
# ---------------------------------------------------------------------------
tab1, tab2, tab3, tab4 = st.tabs(
    ["🎨 ปก 1:1 & พรีวิว 4 หน้า", "📄 ตัวอย่างทุกหน้า & เฉลย", "📋 สรุปรายละเอียดรายหน้า", "🛍️ ข้อมูลลงขาย TpT"]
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
            st.info(f"หน้าพรีวิวที่เลือก: {preview_page_nums} (ติดตั้ง PyMuPDF เพื่อแสดงภาพพรีวิว)")

with tab2:
    all_rendered = _render_pdf_to_png_bytes_list(full_pdf, zoom=1.2)
    if all_rendered:
        view_cols = st.columns(3)
        for idx, png_b in enumerate(all_rendered):
            lbl = f"ใบงาน หน้า {idx + 1}" if idx < len(pages_data) else f"เฉลย หน้า {idx + 1 - len(pages_data)}"
            with view_cols[idx % 3]:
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
