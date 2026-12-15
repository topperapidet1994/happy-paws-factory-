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


def _normalize_topic_text(raw_text: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(raw_text or "").strip().lower())
    cleaned = re.sub(r"[^a-z0-9ก-ฮะ-์\s]+", "", cleaned)
    return cleaned.strip()


def _classify_topic_strand(label: str) -> str:
    low = label.lower()
    if any(k in low for k in ("count", "match", "number", "ten frame", "place value", "นับ", "จำนวน", "หลัก")):
        return "1. Numbers & Counting"
    if any(k in low for k in ("add", "sum", "plus", "บวก")):
        return "2. Addition"
    if any(k in low for k in ("sub", "minus", "take away", "ลบ")):
        return "3. Subtraction"
    if any(k in low for k in ("compare", "greater", "less", "pattern", "order", "sequence", "เปรียบเทียบ", "แบบรูป", "ลำดับ")):
        return "4. Comparison & Patterns"
    return "5. Mixed & Applied Skills"


def _build_deduped_topic_structure(raw_topic_map: dict) -> dict[str, dict]:
    """
    ตัดหัวข้อที่ซ้ำกันออก (โดยเน้นความชัดเจนของโครงสร้างและลำดับต้นฉบับ)
    คืนค่าเป็น dict ที่เรียงตามหมวดโครงสร้างการเรียนรู้แล้ว
    """
    seen_labels: set[str] = set()
    seen_keys: set[str] = set()
    unique_entries: list[tuple[str, str, str]] = []

    for idx, (t_key, t_val) in enumerate(raw_topic_map.items(), start=1):
        if isinstance(t_val, (list, tuple)) and len(t_val) > 0:
            display_name = str(t_val[0]).strip()
        else:
            display_name = str(t_val).strip()

        norm_label = _normalize_topic_text(display_name)
        norm_key = _normalize_topic_text(str(t_key))

        if not norm_label:
            continue
        if norm_label in seen_labels or (norm_key and norm_key in seen_keys):
            continue

        seen_labels.add(norm_label)
        if norm_key:
            seen_keys.add(norm_key)

        strand = _classify_topic_strand(display_name)
        unique_entries.append((str(t_key), display_name, strand))

    # จัดเรียงตามหมวดโครงสร้าง (strand) แต่คงลำดับเดิมภายในแต่ละหมวด
    strand_order = [
        "1. Numbers & Counting",
        "2. Addition",
        "3. Subtraction",
        "4. Comparison & Patterns",
        "5. Mixed & Applied Skills",
    ]
    ordered_entries: list[tuple[str, str, str]] = []
    for st_name in strand_order:
        ordered_entries.extend([e for e in unique_entries if e[2] == st_name])

    structured: dict[str, dict] = {}
    for seq_no, (t_key, display_name, strand) in enumerate(ordered_entries, start=1):
        structured[t_key] = {
            "order": seq_no,
            "label": display_name,
            "strand": strand,
            "picker_label": f"{seq_no:02d}. {display_name} [{strand.split('. ', 1)[1]}]",
        }
    return structured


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

    if kind in ("count_box", "match_num", "counting") or ("count" in it and _extract_src_name(it)):
        cnt = it.get("count", it.get("target", it.get("answer", "")))
        return f"{kind}:cnt={cnt}:src={_extract_src_name(it)}"

    if "left_n" in it and "right_n" in it:
        op = it.get("op_sym", it.get("op", it.get("operator", "")))
        ans = it.get("answer", "")
        return f"{kind}:op={op}:L={it.get('left_n')}:R={it.get('right_n')}:ans={ans}"

    if "tokens" in it and isinstance(it.get("tokens"), (list, tuple)):
        toks = (
            " ".join(str(v) for _, v in it["tokens"])
            if all(isinstance(x, (list, tuple)) and len(x) >= 2 for x in it["tokens"])
            else " ".join(str(x) for x in it["tokens"])
        )
        return f"{kind}:toks={toks}:ans={it.get('answer', '')}"

    for seq_key in ("sequence", "seq", "pattern", "numbers", "nums"):
        if seq_key in it and isinstance(it.get(seq_key), (list, tuple)):
            seq_str = ",".join(str(x) for x in it[seq_key])
            return f"{kind}:{seq_key}={seq_str}:ans={it.get('answer', '')}"

    if kind in ("compare", "comparison") or ("a" in it and "b" in it):
        a_val = it.get("a", it.get("left", ""))
        b_val = it.get("b", it.get("right", ""))
        sign_val = it.get("sign", it.get("symbol", it.get("answer", "")))
        return f"{kind}:a={a_val}:b={b_val}:sgn={sign_val}"

    for txt_key in ("question", "prompt", "text", "expr", "expression", "label"):
        if it.get(txt_key):
            return f"{kind}:{txt_key}={str(it[txt_key]).strip()}:ans={it.get('answer', '')}"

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
    "ตัดหัวข้อซ้ำ + จัดโครงสร้างตามหมวดทักษะ + กันโจทย์ซ้ำทั้งหน้าและข้ามหน้า"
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
    st.header("3. ตั้งค่าชุดใบงาน & โครงสร้างหัวข้อ")
    grade_level = st.selectbox("ระดับชั้น (Grade Level)", list(GRADE_LEVELS.keys()), index=1)
    subject = st.selectbox("วิชา (Subject)", ["Math"], index=0)

    raw_grade_topic_map = get_topics_for_grade(grade_level)
    structured_topics = _build_deduped_topic_structure(raw_grade_topic_map)
    all_t_keys = list(structured_topics.keys())
    removed_dup_topics_count = max(0, len(raw_grade_topic_map) - len(all_t_keys))

    st.caption(
        f"โครงสร้างหัวข้อพร้อมใช้: **{len(all_t_keys)} หัวข้อไม่ซ้ำ** "
        f"(ตัดหัวข้อซ้ำออกแล้ว {removed_dup_topics_count} หัวข้อ)"
    )

    topic_mode_ui = st.radio(
        "โหมดเลือกหัวข้อ",
        [
            f"ใช้ทุกหัวข้อที่จัดโครงสร้างแล้ว ({len(all_t_keys)} หัวข้อ)",
            "เลือกตามหมวดโครงสร้าง (By Strand)",
            "เลือกผสมหลายหัวข้อ (Mix Topics)",
            "เลือกหัวข้อเดียว (Single Topic)",
        ],
        index=0,
    )

    if topic_mode_ui == "เลือกหัวข้อเดียว (Single Topic)":
        single_t = st.selectbox(
            "เลือกหัวข้อ",
            all_t_keys,
            format_func=lambda k: structured_topics[k]["picker_label"],
        )
        selected_topics = [single_t]
    elif topic_mode_ui == "เลือกตามหมวดโครงสร้าง (By Strand)":
        strands_available = sorted({v["strand"] for v in structured_topics.values()})
        picked_strands = st.multiselect(
            "เลือกหมวดทักษะ",
            strands_available,
            default=strands_available[:2],
        )
        selected_topics = [
            k for k, meta in structured_topics.items() if meta["strand"] in set(picked_strands)
        ] or all_t_keys
    elif topic_mode_ui == "เลือกผสมหลายหัวข้อ (Mix Topics)":
        selected_topics = st.multiselect(
            "เลือกหัวข้อที่ต้องการผสม",
            all_t_keys,
            default=all_t_keys[: min(6, len(all_t_keys))],
            format_func=lambda k: structured_topics[k]["picker_label"],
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
