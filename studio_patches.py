import inspect
import json
import math
import os
import re
import tempfile
import urllib.request
from pathlib import Path

import streamlit as st

from gemini_studio_qa import (
    CoverDesignPlan,
    ListingDesignPlan,
    generate_gemini_cover_and_listing,
    test_and_cache_gemini_connection,
    verify_worksheet_packet,
)
from worksheet_generator import (
    DIFFICULTY_PROFILES,
    FRAME_OPTIONS,
    GRADE_LEVELS,
    WorksheetConfig,
    apply_real_patch_to_pages,
    build_tpt_listing_kit,
    build_zip_bundle,
    deduplicate_packet_items,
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

FONT_CACHE_DIR = Path(tempfile.gettempdir()) / "happy_paws_tpt_fonts"
FONT_CACHE_DIR.mkdir(parents=True, exist_ok=True)

# 10 ฟอนต์ยอดนิยมสำหรับใบงาน TpT (โหลดออนไลน์จาก Google Fonts อัตโนมัติ)
TPT_10_FONTS: list[tuple[str, str]] = [
    ("✨ Fredoka (TpT Cute Rounded)", "Fredoka:wght@600"),
    ("✨ Baloo 2 (TpT Playful Kids)", "Baloo+2:wght@600"),
    ("✨ Nunito (TpT Friendly Clean)", "Nunito:wght@700"),
    ("✨ Quicksand (TpT Soft Modern)", "Quicksand:wght@700"),
    ("✨ Patrick Hand (TpT Handwriting)", "Patrick+Hand"),
    ("✨ Comfortaa (TpT Bubble Round)", "Comfortaa:wght@700"),
    ("✨ Indie Flower (TpT Sketchy Fun)", "Indie+Flower"),
    ("✨ Caveat (TpT Marker Note)", "Caveat:wght@700"),
    ("✨ Chewy (TpT Bold Cartoon)", "Chewy"),
    ("✨ Gloria Hallelujah (TpT Classroom)", "Gloria+Hallelujah"),
]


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
def _prepare_tpt_10_fonts_cached() -> dict[str, str]:
    ready: dict[str, str] = {}
    local_fonts = discover_available_fonts()
    local_norm = {
        re.sub(r"[^a-z0-9]+", "", k.lower()): v
        for k, v in local_fonts.items()
    }
    for label, css_fam in TPT_10_FONTS:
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
    for lbl, css_fam in TPT_10_FONTS:
        if lbl == font_choice:
            dl = _download_tpt_font_ttf(lbl, css_fam)
            if dl and dl.exists():
                return dl
    return None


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


@st.cache_data(show_spinner=False)
def _render_pdf_to_png_bytes_list(
    pdf_bytes: bytes,
    zoom: float = 1.2,
    page_indices: tuple[int, ...] | list[int] | None = None,
) -> list[tuple[int, bytes]]:
    if not fitz or not pdf_bytes:
        return []
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    out: list[tuple[int, bytes]] = []
    mat = fitz.Matrix(zoom, zoom)
    total = len(doc)
    indices = list(page_indices) if page_indices is not None else list(range(total))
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


def _serialize_item_for_cache(it: dict) -> str:
    try:
        return json.dumps(it, sort_keys=True, default=str, ensure_ascii=False)
    except Exception:
        return str(it)


def _pages_render_signature(pages_data: list) -> tuple:
    sig_list = []
    for p in pages_data:
        items_sig = tuple(_serialize_item_for_cache(it) for it in getattr(p, "items", []))
        sig_list.append(
            (
                getattr(p, "title", ""),
                getattr(p, "instruction", ""),
                getattr(p, "layout_id", ""),
                getattr(p, "accent_hex", ""),
                getattr(p, "format_kind", ""),
                items_sig,
            )
        )
    return tuple(sig_list)


@st.cache_data(show_spinner=False)
def _render_pdf_bundle_cached(
    pages_sig: tuple,
    _pages_data: list,
    grade_level: str,
    subject: str,
    difficulty: str,
    frame_style: str,
    font_choice: str,
    font_path_str: str,
    include_answer_key: bool,
    seed_val: int,
) -> dict:
    # ใช้ signature ของ pages_sig ใน cache key ผ่าน argument ชัดเจนเพื่อไม่ให้ cache ชนกัน
    _ = (pages_sig, seed_val)
    temp_cfg = _build_safe_config(
        grade_level=grade_level,
        subject=subject,
        difficulty=difficulty,
        frame_style=frame_style,
        font_choice=font_choice,
        include_answer_key=include_answer_key,
        seed=int(seed_val),
    )
    eff_font = Path(font_path_str) if font_path_str and Path(font_path_str).exists() else None

    full_pdf = render_pdf_from_pages(
        _pages_data,
        temp_cfg,
        custom_font_path=eff_font,
        include_answer_key=include_answer_key,
    )
    ws_only_pdf = render_pdf_from_pages(
        _pages_data,
        temp_cfg,
        custom_font_path=eff_font,
        include_answer_key=False,
    )
    preview_page_nums = select_4_preview_pages(_pages_data)
    preview_pdf = render_pdf_from_pages(
        _pages_data,
        temp_cfg,
        custom_font_path=eff_font,
        page_subset=preview_page_nums,
        include_answer_key=False,
    )
    preview_pngs: list[tuple[int, bytes]] = []
    if fitz and ws_only_pdf:
        doc_full = fitz.open(stream=ws_only_pdf, filetype="pdf")
        for p_num in preview_page_nums:
            if 1 <= p_num <= len(doc_full):
                pix = doc_full[p_num - 1].get_pixmap(matrix=fitz.Matrix(1.3, 1.3), alpha=False)
                preview_pngs.append((p_num, pix.tobytes("png")))
        doc_full.close()

    cover_first_3 = _render_pdf_to_png_bytes_list(ws_only_pdf, zoom=1.0, page_indices=(0, 1, 2))
    return {
        "full_pdf": full_pdf,
        "preview_pdf": preview_pdf,
        "preview_page_nums": preview_page_nums,
        "preview_pngs": preview_pngs,
        "cover_first_3_bytes": [b for _, b in cover_first_3],
    }


@st.cache_data(show_spinner=False)
def _build_cover_and_zip_cached(
    pages_sig: tuple,
    _pages_data: list,
    grade_level: str,
    subject: str,
    difficulty: str,
    frame_style: str,
    font_choice: str,
    seed_val: int,
    full_pdf: bytes,
    preview_pdf: bytes,
    preview_pngs: list[tuple[int, bytes]],
    cover_first_3_bytes: list[bytes],
    categories_signature: tuple[tuple[str, int], ...],
    _categories_map: dict[str, list[Path]],
    cover_key: tuple,
    _cover_plan: CoverDesignPlan,
    listing_key: tuple,
    _listing_plan: ListingDesignPlan,
) -> dict:
    _ = (pages_sig, categories_signature, cover_key, listing_key)
    temp_cfg = _build_safe_config(
        grade_level=grade_level,
        subject=subject,
        difficulty=difficulty,
        frame_style=frame_style,
        font_choice=font_choice,
        seed=int(seed_val),
    )
    cover_png = render_square_cover_png(
        temp_cfg,
        _pages_data,
        cover_first_3_bytes,
        _categories_map,
        size_px=1200,
        cover_plan=_cover_plan,
    )
    listing_dict = {
        "title": _listing_plan.title,
        "tags": _listing_plan.tags,
        "description": _listing_plan.description,
    }
    zip_bytes = build_zip_bundle(full_pdf, preview_pdf, cover_png, preview_pngs, listing_dict, int(seed_val))
    return {
        "cover_png": cover_png,
        "listing_kit": listing_dict,
        "zip_bytes": zip_bytes,
    }


def _extract_src_name(it: dict) -> str:
    src = it.get("src")
    if isinstance(src, (list, tuple)) and len(src) > 0:
        return str(src[0])
    if src is not None:
        return str(src)
    for k in ("img_path", "image_path", "image", "icon"):
        if it.get(k):
            return str(it[k])
    return ""


def _item_signature(it: dict, fmt_kind: str) -> str:
    kind = str(fmt_kind or it.get("format_kind") or "default").strip().lower()

    # 1. รูปภาพนับจำนวน / จับคู่จำนวน
    if kind in ("count_box", "match_num", "counting") or ("count" in it and _extract_src_name(it)):
        cnt = it.get("count", it.get("target", it.get("answer", "")))
        return f"{kind}:cnt={cnt}:src={_extract_src_name(it)}"

    # 2. โจทย์บวกลบคูณหาร 2 ตัวเลข
    if "left_n" in it and "right_n" in it:
        op = it.get("op_sym", it.get("op", it.get("operator", "")))
        ans = it.get("answer", "")
        return f"{kind}:op={op}:L={it.get('left_n')}:R={it.get('right_n')}:ans={ans}"

    # 3. โจทย์ลำดับ / รูปแบบ / ช่องว่าง (tokens / seq / pattern)
    if "tokens" in it and isinstance(it.get("tokens"), (list, tuple)):
        toks = " ".join(str(v) for _, v in it["tokens"] if isinstance(_, (int, str)) or True) if all(
            isinstance(x, (list, tuple)) and len(x) >= 2 for x in it["tokens"]
        ) else " ".join(str(x) for x in it["tokens"])
        return f"{kind}:toks={toks}:ans={it.get('answer', '')}"

    for seq_key in ("sequence", "seq", "pattern", "numbers", "nums"):
        if seq_key in it and isinstance(it.get(seq_key), (list, tuple)):
            seq_str = ",".join(str(x) for x in it[seq_key])
            return f"{kind}:{seq_key}={seq_str}:ans={it.get('answer', '')}"

    # 4. โจทย์เปรียบเทียบ (>, <, = หรือ compare)
    if kind in ("compare", "comparison") or ("a" in it and "b" in it):
        a_val = it.get("a", it.get("left", ""))
        b_val = it.get("b", it.get("right", ""))
        sign_val = it.get("sign", it.get("symbol", it.get("answer", "")))
        return f"{kind}:a={a_val}:b={b_val}:sgn={sign_val}"

    # 5. โจทย์ข้อความ / คำถาม / ตัวเลือก
    for txt_key in ("question", "prompt", "text", "expr", "expression", "label"):
        if it.get(txt_key):
            return f"{kind}:{txt_key}={str(it[txt_key]).strip()}:ans={it.get('answer', '')}"

    # 6. Fallback แบบเจาะจงเนื้อหา (ไม่ใช้ idx เพียงอย่างเดียว เพื่อจับโจทย์ซ้ำข้ามข้อ/ข้ามหน้าได้จริง)
    fallback_dict = {k: v for k, v in it.items() if k not in ("idx", "index", "q_num", "item_no", "pos")}
    if fallback_dict:
        return f"{kind}:{_serialize_item_for_cache(fallback_dict)}"

    return f"{kind}:ans={it.get('answer', '')}"


def _count_duplicate_issues(pages: list) -> tuple[int, int]:
    within_page_dups = 0
    cross_page_dups = 0
    seen_all: set[str] = set()
    for p in pages:
        fmt_kind = getattr(p, "format_kind", "")
        seen_in_page: set[str] = set()
        for it in getattr(p, "items", []):
            if not isinstance(it, dict):
                it = {"value": str(it)}
            sig = _item_signature(it, fmt_kind)

            if sig in seen_in_page:
                within_page_dups += 1
            else:
                seen_in_page.add(sig)

            g_sig = f"{fmt_kind}|{sig}"
            if g_sig in seen_all:
                cross_page_dups += 1
            else:
                seen_all.add(g_sig)
    return within_page_dups, cross_page_dups


st.title("🐾 Happy Paws Learning — Worksheet Studio")
st.caption(
    '8.5" x 11" US Letter • เลือกฟอนต์ TpT 10 แบบบนหัวกรอบพรีวิวได้ทันที • '
    "กันโจทย์ซ้ำทั้งหน้าและข้ามหน้า + ปุ่มคลิกเดียวแก้โจทย์ซ้ำจริงร่วมกับ Gemini"
)

if "std_seed_val" not in st.session_state:
    st.session_state["std_seed_val"] = 2026
if "active_font_choice" not in st.session_state:
    st.session_state["active_font_choice"] = TPT_10_FONTS[0][0]
if "gemini_conn_state" not in st.session_state:
    st.session_state["gemini_conn_state"] = {
        "connected": False,
        "api_key": "",
        "last_tested_key": "",
        "model": "gemini-2.5-flash",
        "message": "ยังไม่เชื่อมต่อ Gemini API",
    }
if "dedup_status_msg" not in st.session_state:
    st.session_state["dedup_status_msg"] = ""

secret_gemini_key = _get_secret("GEMINI_API_KEY", "")
initial_key_input = st.session_state["gemini_conn_state"]["api_key"] or secret_gemini_key

with st.sidebar:
    st.header("1. เชื่อมต่อ Gemini API (จำถาวรตลอดเซสชัน)")
    user_gemini_key = st.text_input(
        "GEMINI_API_KEY",
        value=initial_key_input,
        type="password",
        key="gemini_key_input",
    )
    active_gemini_key = (user_gemini_key or secret_gemini_key).strip()
    conn_state = st.session_state["gemini_conn_state"]

    if active_gemini_key and conn_state.get("last_tested_key") != active_gemini_key:
        ok, mdl, msg = test_and_cache_gemini_connection(active_gemini_key)
        st.session_state["gemini_conn_state"] = {
            "connected": ok,
            "api_key": active_gemini_key,
            "last_tested_key": active_gemini_key,
            "model": mdl,
            "message": msg,
        }
        conn_state = st.session_state["gemini_conn_state"]

    c_conn1, c_conn2 = st.columns([2, 1])
    with c_conn1:
        if conn_state["connected"]:
            st.success("✅ เชื่อมต่อแล้ว")
        else:
            st.caption(conn_state["message"])
    with c_conn2:
        if st.button("รีเช็ก", key="recheck_gemini_btn"):
            ok, mdl, msg = test_and_cache_gemini_connection(active_gemini_key)
            st.session_state["gemini_conn_state"] = {
                "connected": ok,
                "api_key": active_gemini_key,
                "last_tested_key": active_gemini_key,
                "model": mdl,
                "message": msg,
            }
            st.rerun()

    st.divider()
    st.header("2. รูปภาพโจทย์ & อัปโหลดฟอนต์ (.ttf)")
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

    st.divider()
    st.header("3. ตั้งค่าชุดใบงาน")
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

    frame_style = st.selectbox("สไตล์กรอบ (Frame Style)", list(FRAME_OPTIONS.keys()), index=0, key="frame_dropdown_main")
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


tpt_10_map = _prepare_tpt_10_fonts_cached()
other_fonts_map = discover_available_fonts(extra_font_path=custom_font_path)
combined_font_names: list[str] = []
for lbl, _ in TPT_10_FONTS:
    if lbl not in combined_font_names:
        combined_font_names.append(lbl)
for k in other_fonts_map.keys():
    if k not in combined_font_names:
        combined_font_names.append(k)
if "Auto (Default)" not in combined_font_names:
    combined_font_names.append("Auto (Default)")

current_font_choice = st.session_state["active_font_choice"]
if current_font_choice not in combined_font_names:
    current_font_choice = combined_font_names[0]
    st.session_state["active_font_choice"] = current_font_choice

effective_font_path = _resolve_font_override(current_font_choice, custom_font_path, tpt_10_map)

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
    font_choice=current_font_choice,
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
    fresh_pages = generate_packet_data(cfg, categories_map)
    fresh_pages, _ = deduplicate_packet_items(fresh_pages, cfg, categories_map, seed_val=int(seed))
    st.session_state["std_pages_data"] = fresh_pages
    st.session_state["std_last_cfg_key"] = cfg_key
    st.session_state["dedup_status_msg"] = ""

pages_data = st.session_state["std_pages_data"]

grade_short = GRADE_LEVELS.get(cfg.grade_level, {}).get("grade_tag", cfg.grade_level)
fallback_listing_raw = build_tpt_listing_kit(cfg, pages_data)

if "cover_plan" not in st.session_state or st.session_state.get("cover_plan_grade") != grade_short:
    st.session_state["cover_plan"] = CoverDesignPlan(
        headline=f"{grade_short} Math",
        subheadline=f"{cfg.difficulty} Skill Pack",
        badge_text="NO PREP",
        source="Standard Local Design",
    )
    st.session_state["cover_plan_grade"] = grade_short

if "listing_plan" not in st.session_state or st.session_state.get("listing_plan_key") != (grade_short, cfg.difficulty, len(pages_data)):
    st.session_state["listing_plan"] = ListingDesignPlan(
        title=fallback_listing_raw["title"],
        tags=fallback_listing_raw["tags"],
        description=fallback_listing_raw["description"],
        source="Standard Local Design",
    )
    st.session_state["listing_plan_key"] = (grade_short, cfg.difficulty, len(pages_data))

cover_plan: CoverDesignPlan = st.session_state["cover_plan"]
listing_plan: ListingDesignPlan = st.session_state["listing_plan"]


def _gemini_guided_seed_and_dedup(current_pages: list) -> tuple[list, int, str]:
    seed_offset = 0
    gemini_note = ""
    conn = st.session_state.get("gemini_conn_state", {})
    if conn.get("connected") and conn.get("api_key"):
        try:
            from google import genai  # type: ignore

            client = genai.Client(api_key=conn["api_key"])
            resp = client.models.generate_content(
                model=conn.get("model") or "gemini-2.5-flash",
                contents=(
                    f"Given math worksheet grade '{cfg.grade_level}', difficulty '{cfg.difficulty}', "
                    f"and {len(current_pages)} pages, return only a single integer between 10 and 9999 "
                    f"as a fresh non-repeating variation seed."
                ),
            )
            txt = (getattr(resp, "text", "") or "").strip()
            m = re.search(r"\b(\d{2,4})\b", txt)
            if m:
                seed_offset = int(m.group(1))
                gemini_note = f" (Gemini ช่วยจัดชุด Seed +{seed_offset})"
        except Exception:
            gemini_note = ""

    pgs = current_pages
    total_changed = 0
    for pass_i in range(8):
        pgs, chg = deduplicate_packet_items(
            pgs,
            cfg,
            categories_map,
            seed_val=int(seed) + seed_offset + pass_i * 37,
        )
        total_changed += chg
        w_dup, c_dup = _count_duplicate_issues(pgs)
        if w_dup == 0 and c_dup == 0:
            break

    w_after, c_after = _count_duplicate_issues(pgs)
    summary = (
        f"แก้โจทย์ซ้ำเสร็จสิ้น ({total_changed} จุด){gemini_note} — "
        f"ซ้ำในหน้าเดียวกัน: {w_after} จุด, ซ้ำข้ามหน้า: {c_after} จุด"
    )
    return pgs, total_changed, summary


def _run_one_click_dedup():
    current_pgs = st.session_state["std_pages_data"]
    new_pgs, _, summary = _gemini_guided_seed_and_dedup(current_pgs)
    st.session_state["std_pages_data"] = new_pgs
    st.session_state["dedup_status_msg"] = summary


col_a1, col_a2, col_a3 = st.columns([1.1, 1.1, 2.2])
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
        fresh = generate_packet_data(cfg, categories_map)
        fresh, _ = deduplicate_packet_items(fresh, cfg, categories_map, seed_val=next_seed)
        st.session_state["std_pages_data"] = fresh
        st.session_state["std_last_cfg_key"] = new_cfg_key
        st.session_state["dedup_status_msg"] = ""
        st.rerun()

with col_a2:
    if st.button("🖼️ เปลี่ยนภาพโจทย์ทั้งชุด", use_container_width=True):
        st.session_state["std_pages_data"] = [
            rebind_page_to_categories(p, categories_map, selected_categories, seed_salt=int(seed))
            for p in pages_data
        ]
        st.rerun()

with col_a3:
    with st.expander("✏️ แก้ไขหน้าใบงาน / กรอบ / โจทย์ แบบเรียลไทม์"):
        p_target = st.number_input("เลือกหน้าใบงาน", min_value=1, max_value=len(pages_data), value=1, key="rt_page_num")
        current_pg = pages_data[int(p_target) - 1]
        st.caption(f"หน้า {int(p_target)} ปัจจุบัน: **{current_pg.title}** | กรอบ: `{cfg.frame_style}` | ฟอนต์: `{cfg.font_choice}`")
        i_target = st.number_input("ข้อที่", min_value=1, max_value=20, value=1, key="rt_item_num")
        act_choice = st.selectbox(
            "เลือกรายการที่ต้องการแก้",
            [
                "เปลี่ยนหัวข้อหน้านี้ (Title)",
                "เปลี่ยนคำสั่งหน้านี้ (Instruction)",
                "แก้ตัวเลขข้อนี้ (Update Numbers)",
                "สุ่มรูปภาพข้อนี้ใหม่ (Change Picture)",
                "สุ่มหน้านี้ใหม่ทั้งหมด (Regenerate Page)",
            ],
            key="rt_action",
        )
        txt_in = st.text_input(
            "ข้อความหัวข้อหรือคำสั่งใหม่",
            value=current_pg.title if "หัวข้อ" in act_choice else current_pg.instruction,
            key="rt_txt",
        )
        n1_in = st.number_input("ตัวเลข A / จำนวน", min_value=1, max_value=25, value=5, key="rt_n1")
        n2_in = st.number_input("ตัวเลข B / ตัวลบ", min_value=1, max_value=25, value=2, key="rt_n2")
        if st.button("ใช้การแก้ไขทันที", key="rt_apply_btn"):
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


if st.session_state["dedup_status_msg"]:
    st.success(f"✨ {st.session_state['dedup_status_msg']}")

within_dups, cross_dups = _count_duplicate_issues(pages_data)
qa_report = verify_worksheet_packet(pages_data)

if qa_report.passed and within_dups == 0 and cross_dups == 0:
    st.success(
        f"✅ **ตรวจสอบความถูกต้องผ่านทั้งหมด:** {qa_report.checked_pages} หน้า ({qa_report.checked_items} ข้อ) "
        "— ไม่พบโจทย์ซ้ำทั้งในหน้าเดียวกันและข้ามหน้า"
    )
else:
    q_col1, q_col2 = st.columns([3.0, 1.4])
    with q_col1:
        st.info(
            f"🔍 **ตรวจสอบความถูกต้อง:** {qa_report.checked_pages} หน้า ({qa_report.checked_items} ข้อ) "
            f"— พบซ้ำในหน้าเดียวกัน {within_dups} จุด / ซ้ำข้ามหน้า {cross_dups} จุด"
        )
    with q_col2:
        if st.button(
            "⚡ คลิกเดียวแก้โจทย์ซ้ำจริง (Gemini + ระบบกันซ้ำ)",
            type="primary",
            use_container_width=True,
            key="banner_dedup_btn",
        ):
            _run_one_click_dedup()
            st.rerun()


# แยกแคช PDF ออกจากหน้าปกและ ZIP เพื่อให้แก้ปก/ข้อความได้ไวขึ้น
pages_sig = _pages_render_signature(pages_data)
pdf_bundle = _render_pdf_bundle_cached(
    pages_sig=pages_sig,
    _pages_data=pages_data,
    grade_level=cfg.grade_level,
    subject=cfg.subject,
    difficulty=cfg.difficulty,
    frame_style=cfg.frame_style,
    font_choice=cfg.font_choice,
    font_path_str=str(effective_font_path) if effective_font_path else "",
    include_answer_key=bool(include_answer_key),
    seed_val=int(seed),
)

full_pdf = pdf_bundle["full_pdf"]
preview_pdf = pdf_bundle["preview_pdf"]
preview_pngs = pdf_bundle["preview_pngs"]
cover_first_3_bytes = pdf_bundle["cover_first_3_bytes"]

categories_sig = tuple(sorted((k, len(v)) for k, v in categories_map.items()))
cover_key = (
    cover_plan.headline,
    cover_plan.subheadline,
    cover_plan.badge_text,
    cover_plan.bg_top_rgb,
    cover_plan.bg_bot_rgb,
    cover_plan.accent_rgb,
)
listing_key = (
    listing_plan.title,
    listing_plan.tags,
    listing_plan.description,
)

cover_zip_bundle = _build_cover_and_zip_cached(
    pages_sig=pages_sig,
    _pages_data=pages_data,
    grade_level=cfg.grade_level,
    subject=cfg.subject,
    difficulty=cfg.difficulty,
    frame_style=cfg.frame_style,
    font_choice=cfg.font_choice,
    seed_val=int(seed),
    full_pdf=full_pdf,
    preview_pdf=preview_pdf,
    preview_pngs=preview_pngs,
    cover_first_3_bytes=cover_first_3_bytes,
    categories_signature=categories_sig,
    _categories_map=categories_map,
    cover_key=cover_key,
    _cover_plan=cover_plan,
    listing_key=listing_key,
    _listing_plan=listing_plan,
)

cover_png = cover_zip_bundle["cover_png"]
listing_kit = cover_zip_bundle["listing_kit"]
zip_bytes = cover_zip_bundle["zip_bytes"]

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
    [
        "🎨 ปก 1:1 & Gemini ออกแบบปก/รายละเอียด",
        "📄 พรีวิวทุกหน้า & เฉลย (เรียลไทม์)",
        "🛡️ ตรวจสอบความถูกต้อง (QA)",
        "🛍️ ชื่อเรื่อง & รายละเอียดมาตรฐาน TpT",
    ]
)

with tab1:
    c_left, c_right = st.columns([1.05, 1.35])
    with c_left:
        st.markdown("### หน้าปก 1:1 (1200x1200 px)")
        st.image(cover_png, use_container_width=True)
        st.caption(f"แหล่งออกแบบปก: {cover_plan.source} — {cover_plan.style_notes}")
    with c_right:
        st.markdown("### ให้ Gemini ช่วยออกแบบปก & รายละเอียดมาตรฐาน")
        theme_note = st.text_input(
            "โจทย์หรือสไตล์ปกที่ต้องการ (เช่น โทนสีพาสเทลสดใส, เน้นฝึกสมาธิก่อนเรียน)",
            value="",
            key="gemini_cover_note",
        )
        if st.button("✨ ให้ Gemini ออกแบบปก + ชื่อเรื่อง + รายละเอียดมาตรฐาน", type="primary", use_container_width=True):
            if not st.session_state["gemini_conn_state"]["connected"] and active_gemini_key:
                ok, mdl, msg = test_and_cache_gemini_connection(active_gemini_key)
                st.session_state["gemini_conn_state"] = {
                    "connected": ok,
                    "api_key": active_gemini_key,
                    "last_tested_key": active_gemini_key,
                    "model": mdl,
                    "message": msg,
                }
            with st.spinner("กำลังให้ Gemini ออกแบบภาพปกและรายละเอียดมาตรฐาน..."):
                new_cov, new_lst = generate_gemini_cover_and_listing(
                    cfg=cfg,
                    pages=pages_data,
                    api_key=active_gemini_key,
                    model_name=st.session_state["gemini_conn_state"]["model"],
                    custom_theme_note=theme_note,
                )
                st.session_state["cover_plan"] = new_cov
                st.session_state["listing_plan"] = new_lst
                st.rerun()

        st.markdown("#### ปรับข้อความบนปกโดยตรง")
        h1_edit = st.text_input("หัวข้อหลักบนปก", value=cover_plan.headline, key="cov_h1")
        h2_edit = st.text_input("หัวข้อรองบนปก", value=cover_plan.subheadline, key="cov_h2")
        b_edit = st.text_input("ป้ายเน้นบนปก", value=cover_plan.badge_text, key="cov_badge")
        if st.button("อัปเดตข้อความบนปก", key="cov_save_btn"):
            cover_plan.headline = h1_edit.strip() or cover_plan.headline
            cover_plan.subheadline = h2_edit.strip() or cover_plan.subheadline
            cover_plan.badge_text = b_edit.strip() or cover_plan.badge_text
            cover_plan.source = "Custom Edited"
            st.session_state["cover_plan"] = cover_plan
            st.rerun()

        st.markdown("#### พรีวิว 4 หน้าสำหรับ TpT")
        if preview_pngs:
            p_cols = st.columns(2)
            for idx, (p_num, p_bytes) in enumerate(preview_pngs):
                with p_cols[idx % 2]:
                    st.image(p_bytes, caption=f"หน้า {p_num}", use_container_width=True)

with tab2:
    top_f1, top_f2 = st.columns([1.4, 1.6])
    with top_f1:
        safe_font_idx = combined_font_names.index(current_font_choice) if current_font_choice in combined_font_names else 0
        picked_top_font = st.selectbox(
            "🔤 เลือกฟอนต์หัวกรอบใบงาน (10 ฟอนต์ TpT พร้อมใช้ทันที)",
            combined_font_names,
            index=safe_font_idx,
            key="top_frame_font_selector",
        )
        if picked_top_font != st.session_state["active_font_choice"]:
            st.session_state["active_font_choice"] = picked_top_font
            st.rerun()

    total_pdf_pages = len(pages_data) * (2 if include_answer_key else 1)
    per_batch = 12
    num_batches = max(1, math.ceil(total_pdf_pages / per_batch))
    with top_f2:
        batch_idx = st.selectbox(
            f"เลือกช่วงหน้าพรีวิว (ทั้งหมด {total_pdf_pages} หน้า)",
            list(range(num_batches)),
            format_func=lambda b: f"หน้า {b * per_batch + 1} – {min((b + 1) * per_batch, total_pdf_pages)}",
        )

    batch_indices = tuple(range(batch_idx * per_batch, min(total_pdf_pages, (batch_idx + 1) * per_batch)))
    rendered_batch = _render_pdf_to_png_bytes_list(
        full_pdf,
        zoom=1.15,
        page_indices=batch_indices,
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
    st.markdown("### รายงานผลการตรวจสอบความถูกต้องของชุดใบงาน")
    if within_dups > 0 or cross_dups > 0 or qa_report.warnings:
        if st.button("⚡ คลิกเดียวแก้โจทย์ซ้ำทั้งหมดให้ไม่ซ้ำเลย", type="primary", key="qa_tab_dedup_btn"):
            _run_one_click_dedup()
            st.rerun()

    st.write(f"- **จำนวนหน้าใบงานที่ตรวจ:** {qa_report.checked_pages} หน้า")
    st.write(f"- **จำนวนข้อคำถามที่ตรวจ:** {qa_report.checked_items} ข้อ")
    st.write(f"- **ซ้ำในหน้าเดียวกัน:** {within_dups} จุด")
    st.write(f"- **ซ้ำข้ามหน้าในชุดเดียวกัน:** {cross_dups} จุด")
    st.write(f"- **ข้อผิดพลาดคำนวณ (Errors):** {len(qa_report.errors)} รายการ")

    if qa_report.errors:
        st.markdown("#### รายการที่ต้องแก้ไข (Errors)")
        for err_m in qa_report.errors:
            st.error(err_m)
    if within_dups == 0 and cross_dups == 0 and not qa_report.errors:
        st.success("ทุกหน้าและทุกข้อผ่านการตรวจสอบ — ไม่พบโจทย์ซ้ำทั้งในหน้าเดียวกันและข้ามหน้า")

with tab4:
    st.caption(f"แหล่งข้อมูลปัจจุบัน: {listing_plan.source}")
    edited_title = st.text_input("TpT Title (มาตรฐานสูงสุด 100 ตัวอักษร)", value=listing_plan.title, key="lst_title_in")
    edited_tags = st.text_area("TpT Tags", value=listing_plan.tags, height=80, key="lst_tags_in")
    edited_desc = st.text_area("TpT Description", value=listing_plan.description, height=280, key="lst_desc_in")
    if st.button("บันทึกชื่อเรื่อง & รายละเอียดนี้ลงไฟล์ ZIP", key="lst_save_btn"):
        listing_plan.title = edited_title.strip()[:100] or listing_plan.title
        listing_plan.tags = edited_tags.strip() or listing_plan.tags
        listing_plan.description = edited_desc.strip() or listing_plan.description
        listing_plan.source = "Custom Edited"
        st.session_state["listing_plan"] = listing_plan
        st.success("อัปเดตชื่อเรื่องและรายละเอียดลงแพ็กเกจ ZIP เรียบร้อยแล้ว")
        st.rerun()
