import inspect
import json
import math
import os
import re
import tempfile
import urllib.request
from pathlib import Path

import streamlit as st

from template_imitation import (
    ImitatedTemplateSpec,
    analyze_template_for_imitation,
    generate_imitated_packet_data,
    render_imitated_pdf,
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
    zoom: float = 1.2,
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


def _build_standard_artifacts(
    pages_data: list,
    cfg: WorksheetConfig,
    custom_font_path: Path | None,
    include_answer_key: bool,
    categories_map: dict[str, list[Path]],
    seed_val: int,
) -> dict:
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

    cover_first_3 = _render_pdf_to_png_bytes_list(ws_only_pdf, zoom=1.0, page_indices=[0, 1, 2])
    cover_png = render_square_cover_png(
        cfg,
        pages_data,
        [b for _, b in cover_first_3],
        categories_map,
        size_px=1200,
    )

    preview_pngs: list[tuple[int, bytes]] = []
    if fitz:
        doc_full = fitz.open(stream=ws_only_pdf, filetype="pdf")
        for p_num in preview_page_nums:
            if 1 <= p_num <= len(doc_full):
                pix = doc_full[p_num - 1].get_pixmap(matrix=fitz.Matrix(1.3, 1.3), alpha=False)
                preview_pngs.append((p_num, pix.tobytes("png")))
        doc_full.close()

    listing_kit = build_tpt_listing_kit(cfg, pages_data)
    zip_bytes = build_zip_bundle(full_pdf, preview_pdf, cover_png, preview_pngs, listing_kit, int(seed_val))

    return {
        "full_pdf": full_pdf,
        "preview_pdf": preview_pdf,
        "preview_page_nums": preview_page_nums,
        "cover_png": cover_png,
        "preview_pngs": preview_pngs,
        "listing_kit": listing_kit,
        "zip_bytes": zip_bytes,
    }


st.title("🐾 Happy Paws Learning — No Prep Math Worksheet Factory")
st.caption(
    '8.5" x 11" US Letter • แยกโหมดสร้างตามระบบ กับโหมดเลียนแบบใบงานต้นฉบับ (สูงสุด 100 หน้า) • '
    "เปลี่ยนรูป/ตัวเลข/กรอบไม่ซ้ำต้นฉบับ • พรีวิวครบ + เฉลย + ปก 1:1"
)

with st.sidebar:
    st.header("โหมดการทำงาน")
    work_mode = st.radio(
        "เลือกเส้นทางการสร้างใบงาน",
        [
            "1. สร้างตามระบบ (Standard System)",
            "2. เลียนแบบใบงานต้นฉบับ (Imitate Template — แยกต่างหาก)",
        ],
        index=0,
    )

    st.divider()
    st.header("Gemini API (ช่วยวิเคราะห์ภาพตัวอย่าง)")
    secret_gemini_key = _get_secret("GEMINI_API_KEY", "")
    user_gemini_key = st.text_input(
        "GEMINI_API_KEY (ถ้าไม่กรอกจะดึงจาก Secrets หรือใช้ Local Vision)",
        value="",
        type="password",
    )
    active_gemini_key = (user_gemini_key or secret_gemini_key).strip()

    st.divider()
    st.header("รูปภาพโจทย์ & ฟอนต์ (.ttf)")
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


if work_mode.startswith("2."):
    st.subheader("🧩 โหมดเลียนแบบใบงานต้นฉบับ (สร้างแยกต่างหากตามเรื่องของภาพ)")
    st.write(
        "อัปโหลดภาพใบงานตัวอย่าง ระบบจะวิเคราะห์เรื่องและโครงสร้างของใบงานนั้น "
        "แล้วสร้างชุดใหม่ (1–100 หน้า) โดยเปลี่ยนรูปภาพ ตัวเลข และกรอบใหม่ไม่ให้ซ้ำต้นฉบับ"
    )

    c_up, c_opt = st.columns([1.1, 1.2])
    with c_up:
        sample_file = st.file_uploader(
            "อัปโหลดภาพใบงานตัวอย่าง (PNG / JPG)",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=False,
            key="imitate_uploader",
        )
        if sample_file is not None:
            st.image(sample_file.getvalue(), caption="ใบงานต้นฉบับที่อัปโหลด", use_container_width=True)

    with c_opt:
        im_pages = st.slider("จำนวนหน้าใบงานที่ต้องการสร้าง (สูงสุด 100 หน้า)", min_value=1, max_value=100, value=25, key="im_pages")
        im_seed = st.number_input("Seed สำหรับสุ่มโจทย์/ภาพใหม่", min_value=1, max_value=999999, value=2026, key="im_seed")
        im_ans_key = st.checkbox("รวมหน้าเฉลยท้ายชุด", value=True, key="im_ans_key")
        im_follow_pal = st.checkbox("อิงโทนสีหลักของใบงานต้นฉบับ (สลับสีเสริมไม่ให้ซ้ำทุกหน้า)", value=True, key="im_follow_pal")
        run_imitate_btn = st.button(
            "🚀 วิเคราะห์เรื่อง & สร้างใบงานเลียนแบบ (แยกจากระบบ)",
            type="primary",
            use_container_width=True,
            disabled=(sample_file is None),
        )

    if run_imitate_btn and sample_file is not None:
        with st.spinner("กำลังวิเคราะห์เรื่องและโครงสร้างของใบงานตัวอย่าง..."):
            spec = analyze_template_for_imitation(
                image_bytes=sample_file.getvalue(),
                mime_type=sample_file.type or "image/png",
                gemini_api_key=active_gemini_key,
            )
            im_pages_list = generate_imitated_packet_data(
                spec=spec,
                categories_map=categories_map,
                selected_categories=selected_categories,
                total_pages=int(im_pages),
                seed=int(im_seed),
                follow_palette=bool(im_follow_pal),
            )
            st.session_state["imitated_spec"] = spec
            st.session_state["imitated_pages"] = im_pages_list
            st.session_state["imitated_include_ans"] = bool(im_ans_key)
            st.session_state["imitated_seed"] = int(im_seed)
            st.session_state.pop("imitated_cache_key", None)
            st.session_state.pop("imitated_artifacts", None)

    im_spec: ImitatedTemplateSpec | None = st.session_state.get("imitated_spec")
    im_pages_data: list | None = st.session_state.get("imitated_pages")

    if im_spec is not None and im_pages_data:
        st.divider()
        st.success(
            f"**วิเคราะห์เรียบร้อย ({im_spec.analysis_source}):** เรื่อง **{im_spec.topic_name}** | "
            f"รูปแบบ `{im_spec.format_kind}` | กริด {im_spec.rows}x{im_spec.cols} | "
            f"จุดคำตอบ: `{im_spec.answer_zone}` | สร้างแล้ว **{len(im_pages_data)} หน้า**"
        )
        if im_spec.raw_summary:
            st.caption(im_spec.raw_summary)

        with st.expander("ปรับแต่งรายละเอียดเรื่องที่วิเคราะห์ได้ก่อนดาวน์โหลด"):
            new_topic = st.text_input("ชื่อเรื่อง (Topic)", value=im_spec.topic_name, key="edit_im_topic")
            new_inst = st.text_input("คำสั่งบนใบงาน (Instruction)", value=im_spec.instruction, key="edit_im_inst")
            if st.button("อัปเดตหัวข้อ & คำสั่งทั้งชุด", key="apply_im_meta"):
                im_spec.topic_name = new_topic.strip() or im_spec.topic_name
                im_spec.instruction = new_inst.strip() or im_spec.instruction
                for idx_p, p_obj in enumerate(im_pages_data):
                    p_obj.title = im_spec.topic_name if idx_p == 0 else f"{im_spec.topic_name} — Practice {idx_p + 1}"
                    p_obj.instruction = im_spec.instruction
                st.session_state["imitated_spec"] = im_spec
                st.session_state["imitated_pages"] = im_pages_data
                st.session_state.pop("imitated_cache_key", None)
                st.rerun()

        inc_ans = bool(st.session_state.get("imitated_include_ans", im_ans_key))
        cur_seed = int(st.session_state.get("imitated_seed", im_seed))
        helper_cfg = _build_safe_config(
            grade_level=im_spec.grade_level,
            difficulty=im_spec.difficulty,
            selected_categories=selected_categories,
            total_pages=len(im_pages_data),
        )

        im_cache_key = (
            id(im_pages_data),
            len(im_pages_data),
            im_spec.topic_name,
            im_spec.instruction,
            im_spec.format_kind,
            im_spec.grade_level,
            im_spec.difficulty,
            font_choice,
            str(custom_font_path),
            inc_ans,
            cur_seed,
        )
        if st.session_state.get("imitated_cache_key") != im_cache_key:
            im_full_pdf = render_imitated_pdf(
                pages=im_pages_data,
                spec=im_spec,
                font_choice=font_choice,
                custom_font_path=custom_font_path,
                include_answer_key=inc_ans,
            )
            im_ws_pdf = render_imitated_pdf(
                pages=im_pages_data,
                spec=im_spec,
                font_choice=font_choice,
                custom_font_path=custom_font_path,
                include_answer_key=False,
            )
            im_prev_nums = select_4_preview_pages(im_pages_data)
            im_prev_pdf = render_imitated_pdf(
                pages=im_pages_data,
                spec=im_spec,
                font_choice=font_choice,
                custom_font_path=custom_font_path,
                page_subset=im_prev_nums,
                include_answer_key=False,
            )
            cover_3 = _render_pdf_to_png_bytes_list(im_ws_pdf, zoom=1.0, page_indices=[0, 1, 2])
            im_cover_png = render_square_cover_png(
                helper_cfg,
                im_pages_data,
                [b for _, b in cover_3],
                categories_map,
                size_px=1200,
            )
            im_prev_pngs: list[tuple[int, bytes]] = []
            if fitz:
                doc_w = fitz.open(stream=im_ws_pdf, filetype="pdf")
                for p_num in im_prev_nums:
                    if 1 <= p_num <= len(doc_w):
                        pix = doc_w[p_num - 1].get_pixmap(matrix=fitz.Matrix(1.3, 1.3), alpha=False)
                        im_prev_pngs.append((p_num, pix.tobytes("png")))
                doc_w.close()
            im_kit = build_tpt_listing_kit(helper_cfg, im_pages_data)
            im_zip = build_zip_bundle(im_full_pdf, im_prev_pdf, im_cover_png, im_prev_pngs, im_kit, cur_seed)
            st.session_state["imitated_cache_key"] = im_cache_key
            st.session_state["imitated_artifacts"] = {
                "full_pdf": im_full_pdf,
                "preview_pdf": im_prev_pdf,
                "cover_png": im_cover_png,
                "zip_bytes": im_zip,
            }

        im_art = st.session_state["imitated_artifacts"]
        im_full_pdf = im_art["full_pdf"]
        im_prev_pdf = im_art["preview_pdf"]
        im_cover_png = im_art["cover_png"]
        im_zip = im_art["zip_bytes"]

        d1, d2, d3, d4 = st.columns(4)
        with d1:
            st.download_button(
                "📄 ดาวน์โหลด PDF ทั้งชุด",
                data=im_full_pdf,
                file_name=f"imitated_{im_spec.format_kind}_{len(im_pages_data)}p_seed_{cur_seed}.pdf",
                mime="application/pdf",
                use_container_width=True,
            )
        with d2:
            st.download_button(
                "👀 พรีวิว 4 หน้า (PDF)",
                data=im_prev_pdf,
                file_name=f"imitated_preview_4p_seed_{cur_seed}.pdf",
                mime="application/pdf",
                use_container_width=True,
            )
        with d3:
            st.download_button(
                "🖼️ ปก 1:1 (PNG)",
                data=im_cover_png,
                file_name="imitated_cover_1x1.png",
                mime="image/png",
                use_container_width=True,
            )
        with d4:
            st.download_button(
                "📦 ดาวน์โหลด ZIP",
                data=im_zip,
                file_name=f"imitated_bundle_{len(im_pages_data)}p_seed_{cur_seed}.zip",
                mime="application/zip",
                use_container_width=True,
            )

        total_pdf_pgs = len(im_pages_data) * (2 if inc_ans else 1)
        per_batch = 12
        num_batches = max(1, math.ceil(total_pdf_pgs / per_batch))
        b_idx = st.selectbox(
            f"เลือกช่วงหน้าพรีวิว (รวม {total_pdf_pgs} หน้า)",
            list(range(num_batches)),
            format_func=lambda b: f"หน้า {b * per_batch + 1} – {min((b + 1) * per_batch, total_pdf_pgs)}",
            key="im_prev_batch",
        )
        batch_imgs = _render_pdf_to_png_bytes_list(
            im_full_pdf,
            zoom=1.15,
            page_indices=list(range(b_idx * per_batch, min(total_pdf_pgs, (b_idx + 1) * per_batch))),
        )
        if batch_imgs:
            cols_ui = st.columns(3)
            for idx_b, (pg_n, png_b) in enumerate(batch_imgs):
                lbl = f"ใบงาน หน้า {pg_n}" if pg_n <= len(im_pages_data) else f"เฉลย หน้า {pg_n - len(im_pages_data)}"
                with cols_ui[idx_b % 3]:
                    st.image(png_b, caption=lbl, use_container_width=True)
        else:
            st.info("ดาวน์โหลดไฟล์ PDF เพื่อเปิดดูครบทุกหน้าครับ")


else:
    if "std_seed_val" not in st.session_state:
        st.session_state["std_seed_val"] = 2026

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
        seed = st.number_input(
            "Seed (สุ่มโจทย์ซ้ำได้)",
            min_value=1,
            max_value=999999,
            value=int(st.session_state["std_seed_val"]),
            key="std_seed_input",
        )
        st.session_state["std_seed_val"] = int(seed)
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
        st.session_state.pop("std_art_cache_key", None)

    pages_data = st.session_state["std_pages_data"]

    col_a1, col_a2, col_a3 = st.columns([1, 1, 2])
    with col_a1:
        if st.button("🎲 สร้างชุดโจทย์ใหม่ทั้งหมด", use_container_width=True):
            next_seed = int(seed) + 1
            st.session_state["std_seed_val"] = next_seed
            cfg.seed = next_seed
            new_cfg_key = (
                cfg.grade_level,
                cfg.difficulty,
                tuple(cfg.selected_topics),
                tuple(cfg.selected_categories),
                cfg.total_pages,
                cfg.seed,
                cfg.topic_order_mode,
            )
            st.session_state["std_pages_data"] = generate_packet_data(cfg, categories_map)
            st.session_state["std_last_cfg_key"] = new_cfg_key
            st.session_state.pop("std_art_cache_key", None)
            st.rerun()
    with col_a2:
        if st.button("🖼️ เปลี่ยนภาพโจทย์ทั้งชุดตามหมวดที่เลือก", use_container_width=True):
            st.session_state["std_pages_data"] = [
                rebind_page_to_categories(p, categories_map, selected_categories, seed_salt=int(seed))
                for p in pages_data
            ]
            st.session_state.pop("std_art_cache_key", None)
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
                st.session_state.pop("std_art_cache_key", None)
                st.success(msg)
                st.rerun()

    art_cache_key = (
        cfg_key,
        cfg.frame_style,
        cfg.font_choice,
        str(custom_font_path),
        cfg.include_answer_key,
        len(pages_data),
        tuple((p.title, p.instruction, p.layout_id, p.accent_hex, len(p.items)) for p in pages_data),
    )
    if st.session_state.get("std_art_cache_key") != art_cache_key:
        st.session_state["std_artifacts"] = _build_standard_artifacts(
            pages_data=pages_data,
            cfg=cfg,
            custom_font_path=custom_font_path,
            include_answer_key=include_answer_key,
            categories_map=categories_map,
            seed_val=int(seed),
        )
        st.session_state["std_art_cache_key"] = art_cache_key

    art = st.session_state["std_artifacts"]
    full_pdf = art["full_pdf"]
    preview_pdf = art["preview_pdf"]
    preview_page_nums = art["preview_page_nums"]
    cover_png = art["cover_png"]
    preview_pngs = art["preview_pngs"]
    listing_kit = art["listing_kit"]
    zip_bytes = art["zip_bytes"]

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
