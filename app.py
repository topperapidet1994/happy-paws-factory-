import copy
import inspect
from pathlib import Path
import streamlit as st

import worksheet_generator as wg

st.set_page_config(page_title="Happy Paws Worksheet Studio", layout="wide")


@st.cache_data(show_spinner=False)
def _pdf_to_pngs(pdf_bytes: bytes, scale: float = 1.35) -> list[bytes]:
    try:
        import fitz  # PyMuPDF
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        out: list[bytes] = []
        mat = fitz.Matrix(scale, scale)
        for page in doc:
            pix = page.get_pixmap(matrix=mat, alpha=False)
            out.append(pix.tobytes("png"))
        return out
    except Exception:
        return []


def _save_uploaded_files(uploaded_files, target_dir: Path) -> list[Path]:
    target_dir.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    for uf in uploaded_files or []:
        dest = target_dir / Path(uf.name).name
        dest.write_bytes(uf.getbuffer())
        saved.append(dest)
    return saved


def _build_config(**kwargs):
    cfg_cls = getattr(wg, "WorksheetConfig")
    try:
        sig = inspect.signature(cfg_cls)
        accepted_params = sig.parameters
        has_var_kw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD for p in accepted_params.values()
        )
        if has_var_kw:
            init_kwargs = dict(kwargs)
            extra_kwargs = {}
        else:
            init_kwargs = {k: v for k, v in kwargs.items() if k in accepted_params}
            extra_kwargs = {k: v for k, v in kwargs.items() if k not in accepted_params}

        instance = cfg_cls(**init_kwargs)
        for k, v in extra_kwargs.items():
            try:
                setattr(instance, k, v)
            except Exception:
                pass
        return instance
    except Exception:
        # Fallback กรณี dataclass หรือ signature พิเศษ
        valid_fields = getattr(cfg_cls, "__dataclass_fields__", None)
        if valid_fields:
            filtered = {k: v for k, v in kwargs.items() if k in valid_fields}
            instance = cfg_cls(**filtered)
            for k, v in kwargs.items():
                if k not in valid_fields:
                    try:
                        setattr(instance, k, v)
                    except Exception:
                        pass
            return instance
        return cfg_cls()


def main():
    st.title("Happy Paws Worksheet Studio")

    if "pages" not in st.session_state:
        st.session_state.pages = None
    if "active_cfg" not in st.session_state:
        st.session_state.active_cfg = None
    if "patch_status" not in st.session_state:
        st.session_state.patch_status = ""

    upload_root = Path("/tmp/worksheet_studio_uploads")
    custom_cat_dirs: dict[str, Path] = {}

    grade_levels = getattr(wg, "GRADE_LEVELS", {"Kindergarten (Ages 5-6)": {"grade_tag": "Kindergarten"}})
    topics_map = getattr(wg, "TOPICS", {"counting": ("Counting & Number Sense", "Count the pictures.")})
    diff_profiles = getattr(wg, "DIFFICULTY_PROFILES", {"Medium": {"label": "Medium", "scale": 1.0}})
    frame_options = getattr(wg, "FRAME_OPTIONS", {"Auto (Varied)": -1})
    layout_modes = getattr(wg, "LAYOUT_MODES", ["Dynamic Mixed (Recommended)"])

    with st.sidebar:
        st.header("ตั้งค่าใบงาน")
        grade_level = st.selectbox("ระดับชั้น", list(grade_levels.keys()), index=min(1, len(grade_levels) - 1))
        subject = st.selectbox(
            "หมวดวิชา",
            ["All Subjects (Mix & Match)", "Math", "Science", "SEL & Life Skills"],
            index=0,
        )
        subj_topics = (
            wg.get_topics_for_subject(subject)
            if hasattr(wg, "get_topics_for_subject")
            else dict(topics_map)
        )
        topic_keys = list(subj_topics.keys())
        selected_topics = st.multiselect(
            "หัวข้อใบงาน (เลือกได้หลายหัวข้อ)",
            options=topic_keys,
            default=topic_keys,
            format_func=lambda k: subj_topics[k][0],
        )

        difficulty = st.selectbox("ระดับความยาก", list(diff_profiles.keys()), index=min(1, len(diff_profiles) - 1))
        total_pages = st.slider("จำนวนหน้าใบงาน (ก่อนเฉลย)", min_value=4, max_value=40, value=10, step=1)
        seed = st.number_input("Seed", min_value=1, max_value=999999, value=2026, step=1)
        topic_order_mode = st.selectbox("การเรียงลำดับหน้า", ["Varied Every Page", "Grouped by Topic"], index=0)
        layout_mode = st.selectbox("รูปแบบการจัดหน้า", layout_modes, index=0)
        frame_style = st.selectbox("รูปแบบกรอบหน้า", list(frame_options.keys()), index=0)

        font_map = wg.discover_available_fonts() if hasattr(wg, "discover_available_fonts") else {}
        uploaded_font = st.file_uploader("อัปโหลดฟอนต์ (.ttf)", type=["ttf"])
        custom_font_path: Path | None = None
        if uploaded_font is not None:
            saved_fonts = _save_uploaded_files([uploaded_font], upload_root / "fonts")
            if saved_fonts:
                custom_font_path = saved_fonts[0]
                font_map[custom_font_path.stem] = str(custom_font_path)
        font_choice = st.selectbox("ฟอนต์หัวข้อ", ["Auto (Default)"] + list(font_map.keys()), index=0)

        include_answer_key = st.checkbox("แนบหน้าเฉลยทับบนหน้าโจทย์", value=True)

        st.divider()
        st.subheader("หมวดหมู่รูปภาพ & อัปโหลด")
        uploaded_imgs = st.file_uploader(
            "อัปโหลดรูปภาพเพิ่มเติม",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
        )
        if uploaded_imgs:
            saved_imgs = _save_uploaded_files(uploaded_imgs, upload_root / "custom_images")
            if saved_imgs:
                custom_cat_dirs["Uploaded Custom"] = upload_root / "custom_images"

        categories_map = wg.scan_categorized_images(extra_category_dirs=custom_cat_dirs)
        all_cats = list(categories_map.keys())
        default_cats = ["Uploaded Custom"] if "Uploaded Custom" in all_cats else all_cats
        selected_categories = st.multiselect("เลือกหมวดหมู่รูปภาพ", options=all_cats, default=default_cats)

        st.divider()
        st.subheader("ปรับแต่งหน้าปก (1:1)")
        cover_badge_text = st.text_input("ข้อความป้ายมุมซ้าย", value="No Prep")
        cover_title_override = st.text_input("หัวข้อหลักหน้าปก (เว้นว่าง = อัตโนมัติ)", value="")
        cover_subtitle_override = st.text_input("หัวข้อรองหน้าปก (เว้นว่าง = อัตโนมัติ)", value="")

        generate_clicked = st.button("สร้างใบงาน", type="primary", use_container_width=True)

    cfg = _build_config(
        grade_level=grade_level,
        subject=subject,
        topic_choice="ALL",
        difficulty=difficulty,
        selected_topics=selected_topics or list(topics_map.keys()),
        selected_categories=selected_categories,
        total_pages=total_pages,
        seed=int(seed),
        topic_order_mode=topic_order_mode,
        include_answer_key=include_answer_key,
        frame_style=frame_style,
        font_choice=font_choice,
        layout_mode=layout_mode,
        cover_title_override=cover_title_override,
        cover_subtitle_override=cover_subtitle_override,
        cover_badge_text=cover_badge_text,
    )

    if generate_clicked:
        st.session_state.pages = wg.generate_packet_data(cfg, categories_map)
        st.session_state.active_cfg = copy.deepcopy(cfg)
        st.session_state.patch_status = f"สร้างใบงาน {len(st.session_state.pages)} หน้าเรียบร้อยแล้ว"

    if st.session_state.pages is None:
        st.info("ยังไม่ได้สร้างใบงาน — ตั้งค่าที่แถบด้านซ้ายแล้วกดปุ่ม **สร้างใบงาน** เพื่อสร้างชุดใบงาน หน้าเฉลย และหน้าปก")
        return

    pages = st.session_state.pages
    active_cfg = st.session_state.active_cfg or cfg
    for attr_name, attr_val in [
        ("frame_style", cfg.frame_style),
        ("font_choice", cfg.font_choice),
        ("include_answer_key", cfg.include_answer_key),
        ("layout_mode", getattr(cfg, "layout_mode", "Dynamic Mixed (Recommended)")),
        ("cover_title_override", getattr(cfg, "cover_title_override", "")),
        ("cover_subtitle_override", getattr(cfg, "cover_subtitle_override", "")),
        ("cover_badge_text", getattr(cfg, "cover_badge_text", "No Prep")),
        ("selected_categories", cfg.selected_categories),
    ]:
        try:
            setattr(active_cfg, attr_name, attr_val)
        except Exception:
            pass

    if st.session_state.patch_status:
        st.success(st.session_state.patch_status)

    with st.expander("แก้ไขเฉพาะจุด / ผูกหมวดหมู่รูปภาพใหม่", expanded=False):
        c1, c2, c3 = st.columns(3)
        with c1:
            p_num = st.number_input("หน้า", min_value=1, max_value=len(pages), value=1, step=1)
            item_num = st.number_input("ข้อ", min_value=1, max_value=20, value=1, step=1)
        with c2:
            action_type = st.selectbox(
                "การแก้ไข",
                [
                    "สุ่มหน้านี้ใหม่ทั้งหมด (Regenerate Page)",
                    "สุ่มรูปภาพข้อนี้ใหม่ (Change Picture)",
                    "เปลี่ยนหัวข้อหน้านี้ (Title)",
                    "เปลี่ยนคำสั่งหน้านี้ (Instruction)",
                    "แก้จำนวน/ตัวเลขข้อนี้",
                ],
            )
            custom_text = st.text_input("ข้อความใหม่ (สำหรับหัวข้อ/คำสั่ง)", value="")
        with c3:
            num_a = st.number_input("ตัวเลขที่ 1", min_value=1, max_value=25, value=5, step=1)
            num_b = st.number_input("ตัวเลขที่ 2", min_value=1, max_value=25, value=3, step=1)

        b_col1, b_col2 = st.columns(2)
        if b_col1.button("ใช้การแก้ไขนี้"):
            st.session_state.pages, msg = wg.apply_real_patch_to_pages(
                st.session_state.pages, int(p_num), int(item_num), action_type, custom_text, int(num_a), int(num_b), active_cfg, categories_map
            )
            st.session_state.patch_status = msg
            st.rerun()

        if b_col2.button("ผูกหมวดหมู่รูปภาพใหม่ทั้งชุด"):
            st.session_state.pages = [
                wg.rebind_page_to_categories(p, categories_map, active_cfg.selected_categories, seed_salt=idx + 1)
                for idx, p in enumerate(st.session_state.pages)
            ]
            st.session_state.patch_status = "ผูกหมวดหมู่รูปภาพใหม่ทั้งชุดเรียบร้อยแล้ว"
            st.rerun()

    pages = st.session_state.pages
    full_pdf = wg.render_pdf_from_pages(
        pages, active_cfg, custom_font_path=custom_font_path, include_answer_key=active_cfg.include_answer_key
    )
    preview_nums = wg.select_4_preview_pages(pages)
    preview_pdf = wg.render_pdf_from_pages(
        pages, active_cfg, custom_font_path=custom_font_path, page_subset=preview_nums, include_answer_key=False
    )

    ws_pngs = _pdf_to_pngs(wg.render_pdf_from_pages(pages, active_cfg, custom_font_path=custom_font_path, include_answer_key=False), scale=1.1)
    ak_pngs = (
        _pdf_to_pngs(wg.render_pdf_from_pages(pages, active_cfg, custom_font_path=custom_font_path, include_answer_key=True), scale=1.1)[len(pages):]
        if active_cfg.include_answer_key
        else []
    )
    cover_png = wg.render_square_cover_png(active_cfg, pages, ws_pngs + ak_pngs, categories_map, size_px=1200)
    preview_png_pairs = [(num, ws_pngs[num - 1]) for num in preview_nums if 1 <= num <= len(ws_pngs)]
    listing_kit = wg.build_tpt_listing_kit(active_cfg, pages)
    zip_bytes = wg.build_zip_bundle(full_pdf, preview_pdf, cover_png, preview_png_pairs, listing_kit, int(active_cfg.seed))

    st.download_button(
        "ดาวน์โหลด ZIP ทั้งชุด (PDF + Preview + Cover + Listing)",
        data=zip_bytes,
        file_name=f"happy_paws_bundle_seed_{active_cfg.seed}.zip",
        mime="application/zip",
        type="primary",
    )

    tab1, tab2, tab3 = st.tabs(["หน้าปก 1:1", "ตัวอย่างใบงาน", "รายละเอียดขาย TpT"])
    with tab1:
        st.image(cover_png, caption="หน้าปก 1:1", use_container_width=True)
        st.download_button("ดาวน์โหลดหน้าปก PNG", data=cover_png, file_name="cover_1x1.png", mime="image/png")
    with tab2:
        all_rendered = _pdf_to_pngs(full_pdf, scale=1.35)
        for idx, img_b in enumerate(all_rendered, start=1):
            st.image(img_b, caption=f"หน้าที่ {idx}", use_container_width=True)
    with tab3:
        st.text_input("Title", value=listing_kit["title"])
        st.text_area("Tags", value=listing_kit["tags"], height=90)
        st.text_area("Description", value=listing_kit["description"], height=240)


if __name__ == "__main__":
    main()
