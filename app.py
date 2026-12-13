import base64
import io
from pathlib import Path

import requests
import streamlit as st

from worksheet_generator import (
    APP_DIR,
    DIFFICULTY_PROFILES,
    GRADE_LEVELS,
    TOPICS,
    WorksheetConfig,
    build_tpt_listing_kit,
    build_worksheet_pdf_bytes,
    build_zip_bundle,
    parse_smart_edit_instructions,
    render_square_cover_png,
    scan_categorized_images,
    select_4_preview_pages,
)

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
    """Read GitHub token, repo, and branch from Streamlit Secrets safely."""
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
    """
    Create or update a file permanently in the GitHub repository via GitHub Contents API.
    """
    token, repo, branch = get_github_secrets()
    if not token or not repo:
        return (
            False,
            "ยังไม่ได้ตั้งค่า [github] token ใน Streamlit Secrets (ไฟล์จะถูกเก็บเฉพาะในเซสชันชั่วคราวจนกว่าจะตั้ง Secrets)",
        )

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
    if "edit_instructions" not in st.session_state:
        st.session_state["edit_instructions"] = []
    if "last_upload_report" not in st.session_state:
        st.session_state["last_upload_report"] = []


def get_merged_categories() -> dict[str, list[Path]]:
    ensure_session_state()
    session_store_root = APP_DIR / "_session_assets"
    cat_dirs: dict[str, Path] = {}
    for cat_name, dir_str in st.session_state["session_cat_dirs"].items():
        p = Path(dir_str)
        if not p.exists():
            p = session_store_root / cat_name
        if p.exists():
            cat_dirs[cat_name] = p
    return scan_categorized_images(extra_category_dirs=cat_dirs)


def get_active_font_path() -> Path | None:
    session_font = APP_DIR / "_session_fonts" / "uploaded_display_font.ttf"
    if session_font.exists():
        return session_font
    return None


def main():
    ensure_session_state()
    st.title("🐾 Happy Paws Math Worksheet & TpT Studio")
    st.caption(
        "8.5\" × 11\" US Letter Worksheets • Unique Layout Every Page • "
        "1:1 Square Cover • 4-Page TpT Preview (PDF + PNG) • Permanent GitHub Asset Sync"
    )

    gh_token, gh_repo, gh_branch = get_github_secrets()
    cats_map = get_merged_categories()
    all_cat_names = sorted(cats_map.keys()) if cats_map else ["Animals"]

    with st.sidebar:
        st.header("🔗 สถานะการเก็บไฟล์ถาวรบน GitHub")
        if gh_token and gh_repo:
            st.success(f"พร้อมบันทึกลง GitHub ถาวร: `{gh_repo}` ({gh_branch})")
        else:
            st.warning("ยังไม่มี `token` ใน Secrets — เพิ่ม `[github]` ใน Streamlit Secrets เพื่อให้ไฟล์อยู่ถาวรบน GitHub")

        st.header("1. Grade, Topic & Difficulty")
        grade_level = st.selectbox("ช่วงชั้น (Grade Level)", list(GRADE_LEVELS.keys()), index=0)
        difficulty = st.selectbox("ความยากง่าย (Difficulty)", list(DIFFICULTY_PROFILES.keys()), index=1)

        topic_keys = list(TOPICS.keys())
        selected_topics = st.multiselect(
            "หัวข้อที่ต้องการออกข้อสอบ (Topics)",
            options=topic_keys,
            default=topic_keys,
            format_func=lambda k: TOPICS[k][0],
        )

        total_pages = st.slider("จำนวนหน้าใบงาน (8.5×11 in)", min_value=5, max_value=30, value=25, step=1)
        seed = st.number_input("Seed (เปลี่ยนเลขเพื่อสุ่มโจทย์/ภาพชุดใหม่)", min_value=1, max_value=9999999, value=2026)

        st.divider()
        st.header("2. อัปโหลดภาพเข้าหมวดหมู่ (เก็บถาวรใน GitHub)")
        selected_categories = st.multiselect(
            "เลือกหมวดหมู่ภาพที่ใช้สร้างใบงาน",
            options=all_cat_names,
            default=all_cat_names,
        )

        target_cat_input = st.text_input("ชื่อหมวดหมู่ (เช่น Animals, Sea, Birds)", value="Animals")
        uploaded_imgs = st.file_uploader(
            "เลือกไฟล์ภาพจากเครื่อง (PNG/JPG/WEBP)",
            type=["png", "jpg", "jpeg", "webp"],
            accept_multiple_files=True,
        )
        if uploaded_imgs and st.button("💾 บันทึกภาพเข้าหมวดหมู่ & ส่งขึ้น GitHub", use_container_width=True):
            clean_cat = target_cat_input.strip().replace("/", "_").replace("\\", "_") or "Animals"
            target_dir = APP_DIR / "_session_assets" / clean_cat
            target_dir.mkdir(parents=True, exist_ok=True)
            reports = []
            for idx, up in enumerate(uploaded_imgs):
                safe_name = Path(up.name).name or f"img_{idx}.png"
                raw = up.getbuffer().tobytes()
                (target_dir / safe_name).write_bytes(raw)
                ok, msg = push_file_to_github(f"assets/{clean_cat}/{safe_name}", raw)
                reports.append(f"{'✅' if ok else '⚠️'} {safe_name}: {msg}")
            st.session_state["session_cat_dirs"][clean_cat] = str(target_dir)
            st.session_state["last_upload_report"] = reports
            st.rerun()

        st.divider()
        st.header("3. อัปโหลดฟอนต์ (.ttf) เก็บถาวรใน GitHub")
        uploaded_font = st.file_uploader("เลือกไฟล์ฟอนต์ (.ttf)", type=["ttf"], accept_multiple_files=False)
        if uploaded_font is not None and st.button("🔤 บันทึกฟอนต์ & ส่งขึ้น GitHub", use_container_width=True):
            font_dir = APP_DIR / "_session_fonts"
            font_dir.mkdir(parents=True, exist_ok=True)
            raw_font = uploaded_font.getbuffer().tobytes()
            local_font = font_dir / "uploaded_display_font.ttf"
            local_font.write_bytes(raw_font)
            orig_name = Path(uploaded_font.name).name or "CustomFont.ttf"
            ok, msg = push_file_to_github(f"fonts/{orig_name}", raw_font)
            st.session_state["last_upload_report"] = [f"{'✅' if ok else '⚠️'} {orig_name}: {msg}"]
            st.rerun()

        if st.session_state["last_upload_report"]:
            with st.expander("ผลลัพธ์การอัปโหลดล่าสุด", expanded=True):
                for line in st.session_state["last_upload_report"]:
                    st.write(line)

        generate_clicked = st.button("🚀 สร้างใบงานชุดใหม่", type="primary", use_container_width=True)

    # Smart Edit / Targeted Patch Box
    st.subheader("✏️ แก้ไขเฉพาะจุด / คำสั่งพิเศษหลังสร้างใบงาน (Smart Page Patch)")
    patch_col1, patch_col2, patch_col3, patch_col4 = st.columns([1.2, 1.2, 3.0, 1.2])
    with patch_col1:
        edit_page_no = st.number_input("หน้าที่จะแก้", min_value=1, max_value=int(total_pages), value=1)
    with patch_col2:
        edit_item_no = st.number_input("ข้อที่ / แถวที่ (0 = ทั้งหน้า)", min_value=0, max_value=20, value=0)
    with patch_col3:
        edit_cmd_text = st.text_input(
            "พิมพ์คำสั่งแก้ไขหรือลักษณะพิเศษ (เช่น 'เลข 8', 'เปลี่ยนหัวข้อเป็น Counting Fun')",
            placeholder="ตัวอย่าง: เลข 8 หรือ เปลี่ยนคำสั่งหน้านี้",
        )
    with patch_col4:
        st.write("")
        add_patch_btn = st.button("➕ เพิ่มคำสั่งแก้", use_container_width=True)

    if add_patch_btn and edit_cmd_text.strip():
        parsed = parse_smart_edit_instructions(edit_cmd_text)
        for p_item in parsed:
            p_item.page_num = int(edit_page_no)
            if int(edit_item_no) > 0:
                p_item.target_item = int(edit_item_no)
            if "หัวข้อ" in edit_cmd_text or "title" in edit_cmd_text.lower():
                p_item.override_title = edit_cmd_text.strip()
            if "คำสั่ง" in edit_cmd_text or "instruction" in edit_cmd_text.lower():
                p_item.override_instruction = edit_cmd_text.strip()
            st.session_state["edit_instructions"].append(p_item)
        st.success(f"บันทึกคำสั่งแก้ไขสำหรับหน้า {int(edit_page_no)} แล้ว — กด 'อัปเดตเฉพาะจุด' เพื่อรีเฟรช")

    if st.session_state["edit_instructions"]:
        with st.expander(f"รายการคำสั่งแก้ไขที่ตั้งไว้ ({len(st.session_state['edit_instructions'])} รายการ)", expanded=True):
            for idx, ed in enumerate(st.session_state["edit_instructions"]):
                st.write(f"{idx + 1}. **Page {ed.page_num}** | Item: `{ed.target_item or 'All'}` | Note: {ed.note}")
            c_apply, c_clear = st.columns([1.5, 1.0])
            apply_patch_clicked = c_apply.button("🔄 อัปเดตเฉพาะจุดที่แก้", type="primary")
            if c_clear.button("🗑️ ล้างคำสั่งแก้ทั้งหมด"):
                st.session_state["edit_instructions"] = []
                st.rerun()
    else:
        apply_patch_clicked = False

    cfg = WorksheetConfig(
        grade_level=grade_level,
        difficulty=difficulty,
        selected_topics=selected_topics or topic_keys,
        selected_categories=selected_categories,
        total_pages=int(total_pages),
        seed=int(seed),
        page_edits=list(st.session_state["edit_instructions"]),
    )

    if "bundle" not in st.session_state or generate_clicked or apply_patch_clicked:
        with st.spinner("กำลังสร้างใบงาน 8.5×11 นิ้ว หน้าปก 1:1 และชุด 4-Page Preview สำหรับ TpT..."):
            merged = get_merged_categories()
            font_path = get_active_font_path()
            full_pdf, specs = build_worksheet_pdf_bytes(cfg, merged, custom_font_path=font_path)
            full_pngs = render_pdf_to_pngs(full_pdf, dpi=135)
            cover_png = render_square_cover_png(cfg, specs, full_pngs, merged, size_px=1200)

            preview_page_nums = select_4_preview_pages(specs)
            preview_pdf, _ = build_worksheet_pdf_bytes(
                cfg, merged, custom_font_path=font_path, page_subset=preview_page_nums
            )
            preview_png_list = render_pdf_to_pngs(preview_pdf, dpi=150)
            preview_png_pairs = [
                (preview_page_nums[i], preview_png_list[i])
                for i in range(min(len(preview_page_nums), len(preview_png_list)))
            ]
            listing_kit = build_tpt_listing_kit(cfg, specs)
            zip_bytes = build_zip_bundle(
                full_pdf=full_pdf,
                preview_pdf=preview_pdf,
                cover_png=cover_png,
                preview_pngs=preview_png_pairs,
                listing_kit=listing_kit,
                seed=int(seed),
            )

            st.session_state["bundle"] = {
                "specs": specs,
                "full_pdf": full_pdf,
                "full_pngs": full_pngs,
                "cover_png": cover_png,
                "preview_page_nums": preview_page_nums,
                "preview_pdf": preview_pdf,
                "preview_png_pairs": preview_png_pairs,
                "listing_kit": listing_kit,
                "zip_bytes": zip_bytes,
            }

    b = st.session_state["bundle"]
    specs = b["specs"]

    d1, d2, d3 = st.columns(3)
    with d1:
        st.download_button(
            "📥 ดาวน์โหลดใบงานเต็ม (8.5×11 PDF)",
            data=b["full_pdf"],
            file_name=f"worksheet_8.5x11_seed_{seed}.pdf",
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
        "📘 หน้าใบงานจริง (8.5×11 in)",
        "🖼️ หน้าปก 1:1 (Square Cover)",
        "⭐ 4-Page TpT Preview (PDF & PNG)",
        "🏷️ ข้อมูลโพสขาย TpT",
    ])

    with tab1:
        p_sel = st.slider("เลือกหน้าใบงาน", min_value=1, max_value=len(specs), value=1)
        cur = specs[p_sel - 1]
        st.markdown(f"**Page {cur.page_num}/{len(specs)}** • `{cur.title}` • {cur.instruction}")
        if p_sel - 1 < len(b["full_pngs"]):
            st.image(b["full_pngs"][p_sel - 1], caption=f"Page {p_sel}: {cur.title}", use_container_width=True)

    with tab2:
        st.markdown("**หน้าปกสัดส่วน 1:1 (1200×1200 px)** ดึงภาพใบงานจริงและหัวข้อที่สร้างขึ้นมาแสดง")
        c_img, c_btn = st.columns([2, 1])
        with c_img:
            st.image(b["cover_png"], caption="1:1 Square Cover Preview", use_container_width=True)
        with c_btn:
            st.download_button(
                "🖼️ ดาวน์โหลดหน้าปก 1:1 (PNG)",
                data=b["cover_png"],
                file_name=f"cover_1x1_seed_{seed}.png",
                mime="image/png",
                type="primary",
                use_container_width=True,
            )

    with tab3:
        st.markdown(
            f"**4 หน้าตัวอย่างสำหรับอัปโหลดขึ้น TpT** (คัดเลือกจากหน้า: `{b['preview_page_nums']}`) "
            "— ดาวน์โหลดเป็น PDF หรือแยกไฟล์ PNG ไปโพสได้เลย"
        )
        st.download_button(
            "📄 ดาวน์โหลด 4-Page Preview (PDF)",
            data=b["preview_pdf"],
            file_name=f"tpt_4_page_preview_seed_{seed}.pdf",
            mime="application/pdf",
        )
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

        st.markdown("### แท็ก / คำค้นหา (Tags & Keywords)")
        st.code(kit["tags"], language="text")

        st.markdown("### รายละเอียดสินค้า (Product Description)")
        st.text_area("คัดลอกไปวางในหน้า Listing ของ Teachers Pay Teachers", value=kit["description"], height=320)


if __name__ == "__main__":
    main()
