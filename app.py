import base64
import copy
from pathlib import Path

import requests
import streamlit as st

import worksheet_generator as wg

st.set_page_config(
    page_title="Happy Paws Worksheet & TpT Studio",
    page_icon="🐾",
    layout="wide",
)


def render_pdf_to_pngs(pdf_bytes: bytes, dpi: int = 140) -> list[bytes]:
    out: list[bytes] = []
    try:
        import fitz  # type: ignore

        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        for page in doc:
            pix = page.get_pixmap(dpi=dpi)
            out.append(pix.tobytes("png"))
        doc.close()
    except Exception:
        pass
    return out


def get_github_secrets() -> tuple[str, str, str]:
    gh_cfg = {}
    if hasattr(st, "secrets"):
        if "github" in st.secrets:
            gh_cfg = dict(st.secrets["github"])
        elif "GITHUB" in st.secrets:
            gh_cfg = dict(st.secrets["GITHUB"])
    token = str(gh_cfg.get("token", "")).strip()
    repo = str(gh_cfg.get("repo", "topperapidet1994/happy-paws-factory-")).strip()
    branch = str(gh_cfg.get("branch", "main")).strip() or "main"
    return token, repo, branch


def push_file_to_github(repo_rel_path: str, file_bytes: bytes) -> tuple[bool, str]:
    token, repo, branch = get_github_secrets()
    if not token or not repo:
        return False, "ยังไม่ได้ตั้งค่า [github] token ใน Streamlit Secrets"

    clean_path = repo_rel_path.lstrip("/")
    api_url = f"https://api.github.com/repos/{repo}/contents/{clean_path}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
    }

    sha = None
    try:
        get_res = requests.get(api_url, headers=headers, params={"ref": branch}, timeout=15)
        if get_res.status_code == 200:
            sha = get_res.json().get("sha")
    except Exception as exc:
        return False, f"เชื่อมต่อ GitHub ไม่สำเร็จ: {exc}"

    payload = {
        "message": f"Upload asset via web app: {clean_path}",
        "content": base64.b64encode(file_bytes).decode("utf-8"),
        "branch": branch,
    }
    if sha:
        payload["sha"] = sha

    try:
        put_res = requests.put(api_url, headers=headers, json=payload, timeout=25)
        if put_res.status_code in (200, 201):
            return True, f"บันทึกถาวรลง GitHub ({repo}) ที่ `{clean_path}` แล้ว"
        return False, f"GitHub ตอบกลับ {put_res.status_code}: {put_res.text[:150]}"
    except Exception as exc:
        return False, f"อัปโหลดขึ้น GitHub ล้มเหลว: {exc}"


def ensure_session_state():
    if "session_cat_dirs" not in st.session_state:
        st.session_state["session_cat_dirs"] = {}
    if "last_upload_report" not in st.session_state:
        st.session_state["last_upload_report"] = []
    if "patch_feedback" not in st.session_state:
        st.session_state["patch_feedback"] = ""
    if "live_frame_style" not in st.session_state:
        st.session_state["live_frame_style"] = "Auto (Varied)"
    if "live_font_choice" not in st.session_state:
        st.session_state["live_font_choice"] = "Auto (Default)"
    if "live_page_categories" not in st.session_state:
        st.session_state["live_page_categories"] = []


def get_merged_categories() -> dict[str, list[Path]]:
    ensure_session_state()
    session_store_root = wg.APP_DIR / "_session_assets"
    cat_dirs: dict[str, Path] = {}
    for cat_name, dir_str in st.session_state["session_cat_dirs"].items():
        p = Path(dir_str)
        if not p.exists():
            p = session_store_root / cat_name
        if p.exists():
            cat_dirs[cat_name] = p
    return wg.scan_categorized_images(extra_category_dirs=cat_dirs)


def get_active_font_path() -> Path | None:
    session_font = wg.APP_DIR / "_session_fonts" / "uploaded_display_font.ttf"
    return session_font if session_font.exists() else None


def rebuild_exports_from_pages(pages, cfg: wg.WorksheetConfig, merged_cats: dict[str, list[Path]]):
    font_path = get_active_font_path()
    full_pdf = wg.render_pdf_from_pages(
        pages,
        cfg,
        custom_font_path=font_path,
        include_answer_key=cfg.include_answer_key,
    )
    full_pngs = render_pdf_to_pngs(full_pdf, dpi=135)
    cover_png = wg.render_square_cover_png(cfg, pages, full_pngs, merged_cats, size_px=1200)

    preview_page_nums = wg.select_4_preview_pages(pages)
    preview_pdf = wg.render_pdf_from_pages(
        pages,
        cfg,
        custom_font_path=font_path,
        page_subset=preview_page_nums,
        include_answer_key=False,
    )
    preview_png_list = render_pdf_to_pngs(preview_pdf, dpi=150)
    preview_png_pairs = [
        (preview_page_nums[i], preview_png_list[i])
        for i in range(min(len(preview_page_nums), len(preview_png_list)))
    ]
    listing_kit = wg.build_tpt_listing_kit(cfg, pages)
    zip_bytes = wg.build_zip_bundle(
        full_pdf=full_pdf,
        preview_pdf=preview_pdf,
        cover_png=cover_png,
        preview_pngs=preview_png_pairs,
        listing_kit=listing_kit,
        seed=cfg.seed,
    )

    st.session_state["pages_data"] = pages
    st.session_state["active_cfg"] = cfg
    st.session_state["bundle"] = {
        "full_pdf": full_pdf,
        "full_pngs": full_pngs,
        "cover_png": cover_png,
        "preview_page_nums": preview_page_nums,
        "preview_pdf": preview_pdf,
        "preview_png_pairs": preview_png_pairs,
        "listing_kit": listing_kit,
        "zip_bytes": zip_bytes,
    }


def main():
    ensure_session_state()
    st.title("🐾 Happy Paws Worksheet & TpT Studio")
    st.caption(
        "No Prep Printable 8.5\" × 11\" Worksheets • Step-by-Step Grade → Subject → Topic Dropdowns • "
        "Real-Time Frame, Font & Image Category Controls • Overlaid Answer Key"
    )

    gh_token, gh_repo, gh_branch = get_github_secrets()
    cats_map = get_merged_categories()
    all_cat_names = sorted(cats_map.keys()) if cats_map else ["Animals"]
    if not st.session_state["live_page_categories"]:
        st.session_state["live_page_categories"] = list(all_cat_names)

    available_fonts = wg.discover_available_fonts(extra_font_path=get_active_font_path())
    font_options = ["Auto (Default)"] + list(available_fonts.keys())

    with st.sidebar:
        st.header("🔗 สถานะ GitHub Storage")
        if gh_token and gh_repo:
            st.success(f"เชื่อมต่อ GitHub ถาวร: `{gh_repo}` ({gh_branch})")
        else:
            st.warning("ยังไม่ได้ตั้ง `[github] token` ใน Secrets")

        st.header("สร้างชุดใบงานตามลำดับ")
        # ๑. เลือกช่วงชั้น
        grade_level = st.selectbox(
            "๑. เลือกช่วงชั้น (Pre-K – Grade 3)",
            list(wg.GRADE_LEVELS.keys()),
            index=1,
        )

        # ๒. เลือกวิชา
        subject_options = ["All Subjects (Mix & Match)"] + list(wg.SUBJECT_TOPICS.keys())
        subject_choice = st.selectbox(
            "๒. เลือกวิชา",
            subject_options,
            index=0,
        )

        # ๓. เลือกหัวข้อ (ดรอปดาวน์) — รองรับมิกซ์ทุกหัวข้อในวิชา หรือเลือกเจาะจงทีละหัวข้อ
        subj_topic_map = wg.get_topics_for_subject(subject_choice)
        topic_dropdown_keys = ["ALL_IN_SUBJECT"] + list(subj_topic_map.keys())
        topic_choice = st.selectbox(
            "๓. เลือกหัวข้อ (มิกซ์รวมได้ หรือเลือกหัวข้อเดียว)",
            options=topic_dropdown_keys,
            index=0,
            format_func=lambda k: (
                f"มิกซ์ทุกหัวข้อใน {subject_choice} (Mix All)"
                if k == "ALL_IN_SUBJECT"
                else subj_topic_map[k][0]
            ),
        )

        if topic_choice == "ALL_IN_SUBJECT":
            active_topics_list = list(subj_topic_map.keys())
            mix_extra = st.multiselect(
                "ปรับแต่งหัวข้อที่มิกซ์รวมกันเพิ่มเติม (เลือกได้ตามต้องการ)",
                options=active_topics_list,
                default=active_topics_list,
                format_func=lambda k: subj_topic_map[k][0],
            )
            selected_topics = mix_extra or active_topics_list
        else:
            selected_topics = [topic_choice]

        difficulty = st.selectbox("ระดับความยาก", list(wg.DIFFICULTY_PROFILES.keys()), index=1)
        topic_order_mode = st.selectbox("การเรียงลำดับหน้า", ["Varied Every Page", "Grouped by Topic"], index=0)
        include_answer_key = st.checkbox("แนบหน้าเฉลยทับบนหน้าโจทย์ (Answer Key)", value=True)

        total_pages = st.slider("จำนวนหน้าใบงาน (8.5×11 in)", min_value=5, max_value=30, value=25, step=1)
        seed = st.number_input("Seed (เปลี่ยนเลขเพื่อสุ่มชุดใหม่)", min_value=1, max_value=9999999, value=2026)

        st.divider()
        st.header("คลังภาพและฟอนต์ (GitHub)")
        selected_categories = st.multiselect(
            "หมวดหมู่ภาพเริ่มต้น",
            options=all_cat_names,
            default=[c for c in st.session_state["live_page_categories"] if c in all_cat_names] or all_cat_names,
        )
        target_cat_input = st.text_input("ชื่อหมวดหมู่ใหม่", value="Animals")
        uploaded_imgs = st.file_uploader(
            "เลือกไฟล์ภาพ (PNG/JPG/WEBP)",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
        )
        if uploaded_imgs and st.button("💾 บันทึกภาพ & ส่งขึ้น GitHub", use_container_width=True):
            clean_cat = target_cat_input.strip().replace("/", "_").replace("\\", "_") or "Animals"
            target_dir = wg.APP_DIR / "_session_assets" / clean_cat
            target_dir.mkdir(parents=True, exist_ok=True)
            reports = []
            for idx, up in enumerate(uploaded_imgs):
                safe_name = Path(up.name).name or f"img_{idx}.png"
                raw = up.getbuffer().tobytes()
                (target_dir / safe_name).write_bytes(raw)
                ok, msg = push_file_to_github(f"assets/{clean_cat}/{safe_name}", raw)
                reports.append(f"{'✅' if ok else '⚠️'} {safe_name}: {msg}")
            st.session_state["session_cat_dirs"][clean_cat] = str(target_dir)
            if clean_cat not in st.session_state["live_page_categories"]:
                st.session_state["live_page_categories"].append(clean_cat)
            st.session_state["last_upload_report"] = reports
            st.rerun()

        uploaded_font = st.file_uploader("เลือกไฟล์ฟอนต์ (.ttf)", type=["ttf"], accept_multiple_files=False)
        if uploaded_font is not None and st.button("🔤 บันทึกฟอนต์ & ส่งขึ้น GitHub", use_container_width=True):
            font_dir = wg.APP_DIR / "_session_fonts"
            font_dir.mkdir(parents=True, exist_ok=True)
            raw_font = uploaded_font.getbuffer().tobytes()
            (font_dir / "uploaded_display_font.ttf").write_bytes(raw_font)
            orig_name = Path(uploaded_font.name).name or "CustomFont.ttf"
            ok, msg = push_file_to_github(f"fonts/{orig_name}", raw_font)
            st.session_state["last_upload_report"] = [f"{'✅' if ok else '⚠️'} {orig_name}: {msg}"]
            st.rerun()

        if st.session_state["last_upload_report"]:
            with st.expander("ผลลัพธ์การอัปโหลดล่าสุด", expanded=True):
                for line in st.session_state["last_upload_report"]:
                    st.write(line)

        generate_clicked = st.button("🚀 สร้างใบงานชุดใหม่ทั้งหมด", type="primary", use_container_width=True)

    cfg = wg.WorksheetConfig(
        grade_level=grade_level,
        subject=subject_choice,
        topic_choice=topic_choice,
        difficulty=difficulty,
        selected_topics=selected_topics,
        selected_categories=selected_categories,
        total_pages=int(total_pages),
        seed=int(seed),
        topic_order_mode=topic_order_mode,
        include_answer_key=include_answer_key,
        frame_style=st.session_state["live_frame_style"],
        font_choice=st.session_state["live_font_choice"],
    )

    if "pages_data" not in st.session_state or generate_clicked:
        with st.spinner("กำลังสร้างใบงาน 8.5×11 นิ้ว หน้าปก No Prep Printable และชุด 4-Page Preview..."):
            merged = get_merged_categories()
            pages = wg.generate_packet_data(cfg, merged)
            rebuild_exports_from_pages(pages, cfg, merged)
            st.session_state["patch_feedback"] = ""

    pages = st.session_state["pages_data"]

    with st.expander("✏️ แก้ไขเฉพาะหน้า / เฉพาะข้อ (แก้ไขได้จริงทันทีโดยไม่กระทบหน้าอื่น)", expanded=False):
        ec1, ec2, ec3 = st.columns([1.0, 1.0, 2.2])
        with ec1:
            edit_page = st.number_input("เลือกหน้าที่", min_value=1, max_value=len(pages), value=1)
        cur_p_obj = pages[int(edit_page) - 1]
        max_items_in_page = max(1, len(cur_p_obj.items))
        with ec2:
            edit_item = st.number_input(
                f"ข้อที่ (หน้านี้มี {max_items_in_page} ข้อ)",
                min_value=1,
                max_value=max_items_in_page,
                value=1,
            )
        with ec3:
            action_type = st.selectbox(
                "เลือกสิ่งที่ต้องการแก้ไข",
                [
                    "เปลี่ยนตัวเลขในข้อนี้ (Change Numbers)",
                    "สุ่มรูปภาพข้อนี้ใหม่ (Change Picture)",
                    "สุ่มหน้านี้ใหม่ทั้งหมด (Regenerate Page)",
                    "เปลี่ยนหัวข้อหน้านี้ (Title)",
                    "เปลี่ยนคำสั่งหน้านี้ (Instruction)",
                ],
            )

        cur_ans = cur_p_obj.items[int(edit_item) - 1].get("answer", "-")
        st.caption(
            f"หน้า {edit_page} ปัจจุบันคือเรื่อง: **{cur_p_obj.title}** | "
            f"ข้อ {edit_item} คำตอบปัจจุบัน: `{cur_ans}`"
        )

        ec4, ec5, ec6 = st.columns([1.0, 1.0, 2.2])
        with ec4:
            new_num_a = st.number_input("ตัวเลขหลัก / ฝั่งซ้าย", min_value=1, max_value=25, value=5)
        with ec5:
            new_num_b = st.number_input("ตัวเลขฝั่งขวา (ถ้ามี)", min_value=1, max_value=25, value=3)
        with ec6:
            new_text_val = st.text_input(
                "ข้อความใหม่ (กรณีเปลี่ยนหัวข้อ หรือ คำสั่งหน้านี้)",
                placeholder="พิมพ์หัวข้อหรือคำสั่งใหม่...",
            )

        if st.button("✅ บันทึกการแก้ไขจุดนี้ทันที", type="primary"):
            with st.spinner(f"กำลังอัปเดตหน้า {edit_page} ข้อ {edit_item}..."):
                merged = get_merged_categories()
                new_pages, msg = wg.apply_real_patch_to_pages(
                    pages=pages,
                    page_num=int(edit_page),
                    item_num=int(edit_item),
                    action_type=action_type,
                    custom_text=new_text_val,
                    num_a=int(new_num_a),
                    num_b=int(new_num_b),
                    cfg=cfg,
                    categories_map=merged,
                )
                rebuild_exports_from_pages(new_pages, cfg, merged)
                st.session_state["patch_feedback"] = msg
                st.rerun()

        if st.session_state["patch_feedback"]:
            st.success(st.session_state["patch_feedback"])

    b = st.session_state["bundle"]
    pages = st.session_state["pages_data"]

    d1, d2, d3 = st.columns(3)
    with d1:
        st.download_button(
            "📥 ดาวน์โหลดใบงานเต็ม (8.5×11 PDF)",
            data=b["full_pdf"],
            file_name=f"no_prep_printable_worksheet_8.5x11_seed_{seed}.pdf",
            mime="application/pdf",
            type="primary",
            use_container_width=True,
        )
    with d2:
        st.download_button(
            "📄 ดาวน์โหลด 4-Page TpT Preview (PDF)",
            data=b["preview_pdf"],
            file_name=f"tpt_4_page_preview_seed_{seed}.pdf",
            mime="application/pdf",
            use_container_width=True,
        )
    with d3:
        st.download_button(
            "📦 ดาวน์โหลดครบชุด (ZIP: PDF + 4 PNG + Cover + TpT Info)",
            data=b["zip_bytes"],
            file_name=f"tpt_packet_seed_{seed}.zip",
            mime="application/zip",
            use_container_width=True,
        )

    st.divider()

    tab1, tab2, tab3, tab4 = st.tabs([
        "📘 หน้าใบงานจริง & เฉลย (8.5×11 in)",
        "🖼️ หน้าปก 1:1 (No Prep Printable)",
        "⭐ 4-Page TpT Preview (PDF & PNG)",
        "🏷️ ข้อมูลโพสขาย TpT",
    ])

    with tab1:
        rt1, rt2, rt3 = st.columns([1.3, 1.3, 1.8])
        with rt1:
            chosen_font_live = st.selectbox(
                "🔤 เปลี่ยนฟอนต์ (เรียลไทม์)",
                options=font_options,
                index=font_options.index(st.session_state["live_font_choice"])
                if st.session_state["live_font_choice"] in font_options
                else 0,
            )
        with rt2:
            frame_keys = list(wg.FRAME_OPTIONS.keys())
            chosen_frame_live = st.selectbox(
                "🖼️ เปลี่ยนกรอบ (เรียลไทม์)",
                options=frame_keys,
                index=frame_keys.index(st.session_state["live_frame_style"])
                if st.session_state["live_frame_style"] in frame_keys
                else 0,
            )
        with rt3:
            valid_live_cats = [c for c in st.session_state["live_page_categories"] if c in all_cat_names] or all_cat_names
            chosen_cats_live = st.multiselect(
                "🐾 หมวดหมู่ภาพที่ใช้ (เรียลไทม์)",
                options=all_cat_names,
                default=valid_live_cats,
            )

        realtime_changed = (
            chosen_font_live != st.session_state["live_font_choice"]
            or chosen_frame_live != st.session_state["live_frame_style"]
            or chosen_cats_live != valid_live_cats
        )
        if realtime_changed:
            cats_changed = chosen_cats_live != valid_live_cats
            st.session_state["live_font_choice"] = chosen_font_live
            st.session_state["live_frame_style"] = chosen_frame_live
            st.session_state["live_page_categories"] = list(chosen_cats_live or all_cat_names)

            updated_cfg = copy.copy(cfg)
            updated_cfg.font_choice = chosen_font_live
            updated_cfg.frame_style = chosen_frame_live
            updated_cfg.selected_categories = list(st.session_state["live_page_categories"])

            merged = get_merged_categories()
            working_pages = (
                [
                    wg.rebind_page_to_categories(
                        p,
                        merged,
                        updated_cfg.selected_categories,
                        seed_salt=updated_cfg.seed,
                    )
                    for p in pages
                ]
                if cats_changed
                else pages
            )
            rebuild_exports_from_pages(working_pages, updated_cfg, merged)
            st.rerun()

        b = st.session_state["bundle"]
        pages = st.session_state["pages_data"]

        total_rendered = max(len(pages), len(b["full_pngs"]))
        p_sel = st.slider("เลือกดูหน้า (ใบงานจริง + หน้าเฉลยทับบนหน้าโจทย์)", min_value=1, max_value=total_rendered, value=1)
        if p_sel <= len(pages):
            cur = pages[p_sel - 1]
            st.markdown(f"**Worksheet Page {cur.page_num}/{len(pages)}** • `{cur.title}` • {cur.instruction}")
        else:
            ak_target = p_sel - len(pages)
            st.markdown(f"**ANSWER KEY — เฉลยทับบนรูปแบบหน้าโจทย์ที่ {ak_target}**")
        if p_sel - 1 < len(b["full_pngs"]):
            st.image(b["full_pngs"][p_sel - 1], use_container_width=True)

    with tab2:
        c_img, c_btn = st.columns([2, 1])
        with c_img:
            st.image(b["cover_png"], caption="1:1 Square Cover — No Prep Printable (1200×1200 px)", use_container_width=True)
        with c_btn:
            st.download_button(
                "🖼️ ดาวน์โหลดหน้าปก 1:1 (PNG)",
                data=b["cover_png"],
                file_name=f"cover_1x1_no_prep_printable_seed_{seed}.png",
                mime="image/png",
                type="primary",
                use_container_width=True,
            )

    with tab3:
        st.markdown(f"**4 หน้าตัวอย่างสำหรับอัปโหลดขึ้น TpT** (คัดเลือกจากหน้า: `{b['preview_page_nums']}`)")
        cols_prev = st.columns(2)
        for idx, (p_num, png_bytes) in enumerate(b["preview_png_pairs"]):
            with cols_prev[idx % 2]:
                st.image(png_bytes, caption=f"Preview Page {p_num}", use_container_width=True)
                st.download_button(
                    f"⬇️ ดาวน์โหลด PNG หน้า {p_num}",
                    data=png_bytes,
                    file_name=f"tpt_preview_page_{p_num}.png",
                    mime="image/png",
                    key=f"dl_prev_png_{p_num}",
                    use_container_width=True,
                )

    with tab4:
        kit = b["listing_kit"]
        st.markdown("### ชื่อสินค้าแนะนำสำหรับ TpT (Title)")
        st.code(kit["title"], language="text")
        st.markdown("### แท็ก / คำค้นหา (Tags)")
        st.code(kit["tags"], language="text")
        st.markdown("### รายละเอียดสินค้า (Product Description)")
        st.text_area("คัดลอกไปวางในหน้า Listing ของ Teachers Pay Teachers", value=kit["description"], height=320)


if __name__ == "__main__":
    main()
