import base64
import copy
import inspect
import io
import json
import math
import os
import random
import re
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import requests
import streamlit as st
from PIL import Image, ImageDraw, ImageFont

st.set_page_config(
    page_title="Happy Paws Learning — Worksheet Studio",
    page_icon="🐾",
    layout="wide",
)

import worksheet_generator as wg
from gemini_config import (
    get_model_candidates,
    get_primary_model,
    normalize_gemini_model,
)
from gemini_studio_qa import (
    LATEST_GEMINI_MODEL,
    CoverDesignPlan,
    ListingDesignPlan,
    generate_creative_math_pack_with_gemini,
    generate_gemini_cover_and_listing,
    test_and_cache_gemini_connection,
    verify_worksheet_packet,
)
from github_image_manager import GitHubImageManager
from github_sync_store import (
    delete_logo_from_github,
    download_category_to_local_dir,
    load_remote_categories_manifest,
    sync_category_files_to_github,
    sync_logo_to_github,
)
from print_mode import (
    PRINT_MODE_COLOR,
    PRINT_MODES,
    apply_print_mode_to_pages,
    apply_print_mode_to_preview_pngs,
    image_bytes_to_bw_line_art,
    is_bw_mode,
)

try:
    from google import genai
    from google.genai import types as genai_types
except Exception:
    genai = None
    genai_types = None

try:
    import fitz  # PyMuPDF
except Exception:
    fitz = None

try:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas as rl_canvas
except Exception:
    letter = None
    rl_canvas = None


def _wg(name: str, fallback=None):
    return getattr(wg, name, fallback)


@dataclass
class _FallbackPage:
    page_num: int = 1
    title: str = "US Math Worksheet"
    instruction: str = "Solve each problem carefully."
    format_kind: str = "add_row"
    layout_id: int = 0
    accent_hex: str = "#1E3A8A"
    tint_hex: str = "#EFF6FF"
    badge_src: tuple[str, str | None] = ("cat", None)
    items: list[dict] = field(default_factory=list)
    extra: dict = field(default_factory=dict)


@dataclass
class _FallbackConfig:
    grade_level: str = "Kindergarten (Ages 5-6)"
    subject: str = "Math"
    topic_choice: str = "ALL_IN_GRADE"
    custom_topic: str = ""
    difficulty: str = "Medium"
    selected_topics: list[str] = field(default_factory=list)
    selected_categories: list[str] = field(default_factory=list)
    total_pages: int = 25
    seed: int = 2026
    variant_offset: int = 0
    topic_order_mode: str = "Varied Every Page"
    include_answer_key: bool = True
    frame_style: str = "Auto (Varied)"
    font_choice: str = "Auto (Default)"
    print_mode: str = PRINT_MODE_COLOR


GRADE_LEVELS = _wg(
    "GRADE_LEVELS",
    {
        "Pre-K (Ages 3-4)": {"min_n": 1, "max_n": 5, "max_add": 5, "grade_tag": "Pre-K"},
        "Kindergarten (Ages 5-6)": {"min_n": 1, "max_n": 10, "max_add": 10, "grade_tag": "Kindergarten"},
        "Grade 1 (Ages 6-7)": {"min_n": 1, "max_n": 15, "max_add": 15, "grade_tag": "Grade 1"},
        "Grade 2 (Ages 7-8)": {"min_n": 2, "max_n": 20, "max_add": 20, "grade_tag": "Grade 2"},
        "Grade 3 (Ages 8-9)": {"min_n": 3, "max_n": 25, "max_add": 25, "grade_tag": "Grade 3"},
    },
)
DIFFICULTY_PROFILES = _wg(
    "DIFFICULTY_PROFILES",
    {
        "Easy": {"label": "Easy", "scale": 0.7},
        "Medium": {"label": "Medium", "scale": 1.0},
        "Challenge": {"label": "Challenge", "scale": 1.25},
    },
)
FRAME_OPTIONS = _wg(
    "FRAME_OPTIONS",
    {
        "Auto (Varied)": -1,
        "Rounded Frame": 0,
        "Double Dashed Frame": 1,
        "Pill Frame": 2,
        "Top-Bottom Bar Frame": 3,
        "Starburst Corner Frame": 4,
        "Scallop Ribbon Frame": 5,
        "Notebook Stitch Frame": 6,
        "Polka Border Frame": 7,
        "Dotted Pastel Frame": 8,
    },
)
WorksheetConfig = _wg("WorksheetConfig", _FallbackConfig)


def _generate_fresh_seed() -> int:
    return random.SystemRandom().randint(100000, 9999999)


def _topic_cycle_key(
    grade_level: str,
    topic_choice: str,
    custom_topic: str,
    selected_topics: list[str] | tuple[str, ...],
) -> tuple:
    return (
        str(grade_level),
        str(topic_choice),
        str(custom_topic or "").strip().lower(),
        tuple(selected_topics or ()),
    )


def _get_variant_offset(cycle_key: tuple) -> int:
    offsets = st.session_state.setdefault("topic_variant_offsets", {})
    return int(offsets.get(cycle_key, 0))


def _advance_variant_offset(cycle_key: tuple, step: int = 1) -> int:
    offsets = st.session_state.setdefault("topic_variant_offsets", {})
    cur = int(offsets.get(cycle_key, 0))
    nxt = cur + max(1, int(step))
    offsets[cycle_key] = nxt
    return nxt


def _fallback_get_topics_for_grade(grade_level: str) -> dict[str, tuple[str, str, str]]:
    grade_topics = _wg("GRADE_TOPICS", {})
    if isinstance(grade_topics, dict) and grade_level in grade_topics:
        return dict(grade_topics[grade_level])
    topics_all = _wg("TOPICS", {})
    if isinstance(topics_all, dict) and topics_all:
        return dict(topics_all)
    return {
        "t_add": ("Add Within 10 (K.OA.A.2)", "Solve each addition problem.", "add_row"),
        "t_sub": ("Subtract Within 10 (K.OA.A.2)", "Solve each subtraction problem.", "sub_row"),
    }


def _fallback_discover_fonts(extra_font_path=None) -> dict[str, str]:
    out: dict[str, str] = {}
    if extra_font_path and Path(extra_font_path).exists():
        p = Path(extra_font_path)
        out[f"✨ {p.stem}"] = str(p)
    return out


def _fallback_scan_images(extra_category_dirs=None) -> dict[str, list[Path]]:
    cats: dict[str, list[Path]] = {}
    for base_d in [Path("assets"), Path("images")]:
        if base_d.exists() and base_d.is_dir():
            imgs = [p for p in sorted(base_d.rglob("*")) if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}]
            if imgs:
                cats[base_d.name.title()] = imgs
    if extra_category_dirs:
        for cat_name, folder in extra_category_dirs.items():
            fp = Path(folder)
            if fp.exists() and fp.is_dir():
                imgs = [p for p in sorted(fp.rglob("*")) if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}]
                if imgs:
                    cats[cat_name] = imgs
    return cats


def _fallback_generate_packet_data(cfg, categories_map):
    g_info = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])
    max_n = int(g_info.get("max_add", g_info.get("max_n", 10)))
    topic_map = _fallback_get_topics_for_grade(cfg.grade_level)
    t_keys = list(cfg.selected_topics) if getattr(cfg, "selected_topics", None) else list(topic_map.keys())
    if not t_keys:
        t_keys = list(topic_map.keys())

    v_offset = int(getattr(cfg, "variant_offset", 0) or 0)
    seed_val = int(getattr(cfg, "seed", _generate_fresh_seed()))
    rng = random.Random(seed_val + v_offset * 7919)
    accents = ["#1E3A8A", "#0F766E", "#B45309", "#7E22CE", "#BE123C"]
    pages_out = []
    n_pages = max(1, int(getattr(cfg, "total_pages", 25)))
    order_mode = str(getattr(cfg, "topic_order_mode", "Varied Every Page"))
    is_custom = getattr(cfg, "topic_choice", "") == "CUSTOM_TOPIC" and bool(str(getattr(cfg, "custom_topic", "")).strip())
    custom_title = str(getattr(cfg, "custom_topic", "")).strip()

    pool_imgs: list[tuple[str, str]] = []
    sel_cats = getattr(cfg, "selected_categories", None) or list(categories_map.keys())
    for cname in sel_cats:
        for ip in categories_map.get(cname, []):
            pool_imgs.append((cname, str(ip)))
    if not pool_imgs:
        for cname, ilist in categories_map.items():
            for ip in ilist:
                pool_imgs.append((cname, str(ip)))

    for p_idx in range(n_pages):
        rotated_p = p_idx + v_offset
        if order_mode == "Grouped by Topic":
            grp_size = max(1, math.ceil(n_pages / max(1, len(t_keys))))
            tk = t_keys[min(len(t_keys) - 1, (rotated_p % max(1, n_pages)) // grp_size)]
        else:
            tk = t_keys[rotated_p % len(t_keys)]

        t_title, t_inst, f_kind = topic_map.get(tk, ("US Math Practice", "Solve each problem.", "add_row"))
        if is_custom:
            t_title = custom_title
            t_inst = f"Practice {custom_title} and show your work."
            if "sub" in custom_title.lower() or "minus" in custom_title.lower() or "-" in custom_title:
                f_kind = "sub_row"
            else:
                f_kind = "add_row"

        items = []
        used_sigs = set()
        for q_i in range(1, 11):
            chosen_src = rng.choice(pool_imgs) if pool_imgs else ("cat", None)
            it = {"idx": q_i, "src": chosen_src, "op_sym": "+", "left_n": 1, "right_n": 1, "answer": "2"}
            for _ in range(80):
                if f_kind == "sub_row":
                    hi = rng.randint(3, max(4, max_n))
                    lo = rng.randint(1, max(1, hi - 1))
                    it = {"idx": q_i, "src": chosen_src, "op_sym": "-", "left_n": hi, "right_n": lo, "answer": str(hi - lo)}
                else:
                    a = rng.randint(1, max(1, max_n - 1))
                    b = rng.randint(1, max(1, max_n - a))
                    it = {"idx": q_i, "src": chosen_src, "op_sym": "+", "left_n": a, "right_n": b, "answer": str(a + b)}
                sig = f"{f_kind}:{it.get('op_sym')}:{it.get('left_n')}:{it.get('right_n')}"
                if sig not in used_sigs:
                    used_sigs.add(sig)
                    break
            items.append(it)

        pages_out.append(
            _FallbackPage(
                page_num=p_idx + 1,
                title=t_title,
                instruction=t_inst,
                format_kind=f_kind,
                layout_id=(rotated_p + rng.randint(0, 8)) % 9,
                accent_hex=accents[rotated_p % len(accents)],
                badge_src=rng.choice(pool_imgs) if pool_imgs else ("cat", None),
                items=items,
                extra={"variant_offset": v_offset},
            )
        )
    return pages_out


def _fallback_render_pdf(pages, cfg, custom_font_path=None, page_subset=None, include_answer_key=True) -> bytes:
    if not rl_canvas or not letter:
        return b""
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=letter)
    w, h = letter
    subset_set = set(page_subset) if page_subset else None

    target_pages = [p for p in pages if (subset_set is None or getattr(p, "page_num", 0) in subset_set)]
    for p in target_pages:
        c.setFont("Helvetica-Bold", 15)
        c.drawString(48, h - 54, f"Page {getattr(p, 'page_num', 1)}: {getattr(p, 'title', 'Worksheet')}")
        c.setFont("Helvetica", 11)
        c.drawString(48, h - 74, str(getattr(p, 'instruction', "")))
        y = h - 108
        for idx, it in enumerate(getattr(p, "items", []), start=1):
            eq = f"{it.get('left_n', '')} {it.get('op_sym', '+')} {it.get('right_n', '')} ="
            c.setFont("Helvetica-Bold", 12)
            c.drawString(56, y, f"{idx}.  {eq}  [   ]")
            y -= 34
            if y < 70:
                break
        c.showPage()

    if include_answer_key and not subset_set:
        for p in target_pages:
            c.setFont("Helvetica-Bold", 15)
            c.drawString(48, h - 54, f"[ANSWER KEY] Page {getattr(p, 'page_num', 1)}: {getattr(p, 'title', 'Worksheet')}")
            y = h - 96
            for idx, it in enumerate(getattr(p, "items", []), start=1):
                eq = f"{it.get('left_n', '')} {it.get('op_sym', '+')} {it.get('right_n', '')} ="
                c.setFont("Helvetica-Bold", 12)
                c.drawString(56, y, f"{idx}.  {eq}  {it.get('answer', '')}")
                y -= 32
                if y < 70:
                    break
            c.showPage()

    c.save()
    return buf.getvalue()


def _fallback_rebind(page, categories_map, selected_categories, seed_salt=2026):
    rng = random.Random(int(seed_salt))
    pool = []
    cats = selected_categories or list(categories_map.keys())
    for c in cats:
        for p in categories_map.get(c, []):
            pool.append((c, str(p)))
    if not pool:
        for c, plist in categories_map.items():
            for p in plist:
                pool.append((c, str(p)))
    if pool:
        page.badge_src = rng.choice(pool)
        for it in getattr(page, "items", []):
            if isinstance(it, dict):
                it["src"] = rng.choice(pool)
                if "left_src" in it:
                    it["left_src"] = rng.choice(pool)
                if "right_src" in it:
                    it["right_src"] = rng.choice(pool)
    return page


def _fallback_patch(pages, p_target, i_target, act_choice, txt_in, n1_in, n2_in, cfg, categories_map):
    if not pages:
        return pages, "ไม่มีหน้าให้แก้ไข"
    p_idx = max(0, min(len(pages) - 1, int(p_target) - 1))
    pg = pages[p_idx]
    if "หัวข้อ" in act_choice:
        pg.title = txt_in.strip() or pg.title
    elif "คำสั่ง" in act_choice:
        pg.instruction = txt_in.strip() or pg.instruction
    elif "ตัวเลข" in act_choice and getattr(pg, "items", None):
        i_idx = max(0, min(len(pg.items) - 1, int(i_target) - 1))
        it = pg.items[i_idx]
        if pg.format_kind == "sub_row":
            hi, lo = max(int(n1_in), int(n2_in) + 1), int(n2_in)
            it["left_n"], it["right_n"], it["answer"] = hi, lo, str(hi - lo)
        else:
            a, b = int(n1_in), int(n2_in)
            it["left_n"], it["right_n"], it["answer"] = a, b, str(a + b)
    return pages, "อัปเดตเรียบร้อยแล้ว"


TPT_MATH_SUB_AREAS = [
    "Algebra",
    "Algebra 2",
    "Applied Math",
    "Arithmetic",
    "Basic Operations",
    "Calculus",
    "Decimals",
    "Financial Literacy",
    "Fractions",
    "Geometry",
    "Graphing",
    "Math Test Prep",
    "Measurement",
    "Mental Math",
    "Money Math",
    "Numbers",
    "Order of Operations",
    "Place Value",
    "PreCalculus",
    "Statistics",
    "Telling Time",
    "Other (Math)",
]


def _inspect_actual_worksheet_packet(pages: list) -> dict:
    kind_counts: dict[str, int] = {}
    actual_titles: list[str] = []
    logizz_styles: list[str] = []
    sample_clues: list[str] = []
    page_breakdowns: list[dict] = []
    total_items = 0

    for idx_p, p in enumerate(pages or [], start=1):
        p_num = int(getattr(p, "page_num", idx_p) or idx_p)
        fkind = str(getattr(p, "format_kind", "") or "add_row").strip()
        kind_counts[fkind] = kind_counts.get(fkind, 0) + 1

        raw_t = str(getattr(p, "title", "") or "").strip()
        clean_t = re.sub(r"\s*\([^)]*\)\s*", "", raw_t).strip()
        clean_t = re.sub(r"\s*-\s*Set\s*#\d+\s*$", "", clean_t, flags=re.I).strip()
        if clean_t and clean_t not in actual_titles:
            actual_titles.append(clean_t)

        inst_t = str(getattr(p, "instruction", "") or "").strip()
        lay_id = getattr(p, "layout_id", 0)
        acc_hex = str(getattr(p, "accent_hex", "") or "").strip()

        extra = getattr(p, "extra", None)
        st_name = ""
        if isinstance(extra, dict):
            st_name = str(extra.get("logizz_style") or "").strip()
            if st_name and st_name not in logizz_styles:
                logizz_styles.append(st_name)

        p_items = getattr(p, "items", None) or []
        item_cnt = len(p_items)
        total_items += item_cnt

        first_sample = ""
        last_sample = ""
        for i_pos, it in enumerate(p_items):
            if not isinstance(it, dict):
                continue
            pr = str(it.get("prompt") or it.get("clue") or "").strip()
            if pr and pr not in sample_clues and len(sample_clues) < 6:
                sample_clues.append(pr)

            if "left_n" in it and "right_n" in it:
                op_s = str(it.get("op_sym") or it.get("kind") or "+").strip()
                desc_it = f"{it.get('left_n')} {op_s} {it.get('right_n')} = {it.get('answer', '?')}"
            elif "count" in it:
                src_lbl = it.get("src", ("item", ""))
                src_name = src_lbl[0] if isinstance(src_lbl, (list, tuple)) and src_lbl else "item"
                desc_it = f"{src_name} x{it.get('count')} -> {it.get('answer', '?')}"
            elif pr:
                desc_it = f"{pr} [ans: {it.get('answer', '?')}]"
            elif "tokens" in it and isinstance(it["tokens"], list):
                tok_txt = " ".join(str(v) for _, v in it["tokens"] if str(v).strip())
                desc_it = f"{tok_txt} [ans: {it.get('answer', '?')}]"
            else:
                desc_it = f"Q{i_pos + 1} [ans: {it.get('answer', '?')}]"

            if i_pos == 0:
                first_sample = desc_it
            if i_pos == len(p_items) - 1:
                last_sample = desc_it

        page_breakdowns.append({
            "page_num": p_num,
            "raw_title": raw_t or clean_t or "Math Worksheet",
            "clean_title": clean_t or "Math Worksheet",
            "instruction": inst_t,
            "format_kind": fkind,
            "layout_id": lay_id,
            "accent_hex": acc_hex,
            "logizz_style": st_name,
            "item_count": item_cnt,
            "first_sample": first_sample,
            "last_sample": last_sample,
        })

    return {
        "page_count": len(pages or []),
        "total_items": total_items,
        "kind_counts": kind_counts,
        "actual_titles": actual_titles,
        "logizz_styles": logizz_styles,
        "sample_clues": sample_clues[:6],
        "page_breakdowns": page_breakdowns,
    }


def _analyze_tpt_listing_metadata(cfg, pages: list, listing_plan: ListingDesignPlan | None = None) -> dict:
    g_tag = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"]).get("grade_tag", "Kindergarten")
    diff_lbl = str(getattr(cfg, "difficulty", "Medium") or "Medium")
    order_mode = str(getattr(cfg, "topic_order_mode", "Varied Every Page") or "Varied Every Page")
    frame_lbl = str(getattr(cfg, "frame_style", "Auto (Varied)") or "Auto (Varied)")
    font_lbl = str(getattr(cfg, "font_choice", "Auto (Default)") or "Auto (Default)")
    mode_lbl = str(getattr(cfg, "print_mode", PRINT_MODE_COLOR) or PRINT_MODE_COLOR)
    has_ak = bool(getattr(cfg, "include_answer_key", True))
    seed_val = getattr(cfg, "seed", "")

    scan = _inspect_actual_worksheet_packet(pages)
    n_pages = scan["page_count"]
    total_items = scan["total_items"]
    kcounts = scan["kind_counts"]
    actual_titles = scan["actual_titles"]
    logizz_styles = scan["logizz_styles"]
    sample_clues = scan["sample_clues"]
    page_breakdowns = scan["page_breakdowns"]
    joined_titles_lower = " ".join(actual_titles).lower()

    candidates: list[tuple[int, str, str]] = []

    logic_n = kcounts.get("logic_grid", 0)
    ops_n = (
        kcounts.get("add_row", 0)
        + kcounts.get("sub_row", 0)
        + kcounts.get("g3_multi_add", 0)
        + kcounts.get("g3_high_sub", 0)
    )
    num_n = (
        kcounts.get("count_box", 0)
        + kcounts.get("match_num", 0)
        + kcounts.get("prek_spot_count", 0)
        + kcounts.get("g1_tenframe_count", 0)
        + kcounts.get("seq_5_fill2", 0)
        + kcounts.get("prek_neighbor_1_5", 0)
        + kcounts.get("compare_sym", 0)
        + kcounts.get("pick_max", 0)
        + kcounts.get("pick_min", 0)
        + kcounts.get("maze_path", 0)
    )

    if logic_n > 0:
        style_desc = ", ".join(logizz_styles) if logizz_styles else "logic clues"
        candidates.append((logic_n * 10 + 25, "Mental Math", f"พบหน้า logic_grid {logic_n} หน้า ({style_desc})"))
        candidates.append((logic_n * 8 + 12, "Arithmetic", f"มีการคำนวณผลบวกและค่าตัวเลขจริงในโจทย์ {logic_n} หน้า"))
    if ops_n > 0:
        candidates.append((ops_n * 10 + 20, "Basic Operations", f"พบหน้าโจทย์การคำนวณ/บวกลบ {ops_n} หน้า"))
        candidates.append((ops_n * 7 + 10, "Arithmetic", f"ฝึกทักษะเลขคณิตพื้นฐาน {ops_n} หน้า"))
    if num_n > 0:
        candidates.append((num_n * 10 + 20, "Numbers", f"พบหน้าเกี่ยวกับจำนวน/การนับ/ลำดับตัวเลข {num_n} หน้า"))
    if "place value" in joined_titles_lower or "tens" in joined_titles_lower or "ones" in joined_titles_lower:
        candidates.append((35, "Place Value", "พบหัวข้อค่าประจำหลัก"))
    if "time" in joined_titles_lower or "clock" in joined_titles_lower:
        candidates.append((35, "Telling Time", "พบหัวข้อการบอกเวลา"))
    if "money" in joined_titles_lower or "coin" in joined_titles_lower:
        candidates.append((35, "Money Math", "พบหัวข้อเงินและเหรียญ"))
    if "fraction" in joined_titles_lower:
        candidates.append((35, "Fractions", "พบหัวข้อเศษส่วน"))
    if "geometry" in joined_titles_lower or "shape" in joined_titles_lower:
        candidates.append((35, "Geometry", "พบหัวข้อรูปทรงเรขาคณิต"))
    if "measure" in joined_titles_lower:
        candidates.append((35, "Measurement", "พบหัวข้อการวัด"))
    if "graph" in joined_titles_lower or "tally" in joined_titles_lower:
        candidates.append((35, "Graphing", "พบหัวข้อแผนภูมิ"))
    if not candidates:
        candidates.append((10, "Arithmetic", f"ชุดใบงานคณิตศาสตร์ระดับ {g_tag} จำนวน {n_pages} หน้า"))

    candidates.sort(key=lambda x: x[0], reverse=True)
    picked_details: list[dict[str, str]] = []
    picked_names: list[str] = []
    for _, sub_name, reason in candidates:
        if sub_name in TPT_MATH_SUB_AREAS and sub_name not in picked_names:
            picked_names.append(sub_name)
            picked_details.append({"subject": sub_name, "reason": reason})
        if len(picked_names) >= 3:
            break

    focus_topic = (
        actual_titles[0] if len(actual_titles) == 1
        else f"{actual_titles[0]} & {actual_titles[1]}" if len(actual_titles) >= 2
        else "Math Practice"
    )
    focus_topic = re.sub(r"\s+", " ", focus_topic).strip()
    auto_title = f"{g_tag} {focus_topic} ({n_pages} Pages, {diff_lbl}) - Printable Math"[:100].strip()

    tags_list = [
        f"{g_tag.lower()} math",
        f"{g_tag.lower()} math worksheets",
        f"{diff_lbl.lower()} math",
        "printable math worksheets",
        "no prep math",
        "answer key included",
        "happy paws learning",
    ]
    for sub_n in picked_names:
        tags_list.append(sub_n.lower())
    for t_name in actual_titles[:6]:
        tags_list.append(t_name.lower()[:40])
    for f_kind in kcounts.keys():
        tags_list.append(f_kind.replace("_", " ").lower()[:40])
    dedup_tags = list(dict.fromkeys(re.sub(r"\s+", " ", tg).strip() for tg in tags_list if tg.strip()))
    auto_tags = ", ".join(dedup_tags[:20])

    format_summary_block = "\n".join(
        f"• {fk}: {cnt} page(s) ({round(cnt * 100 / max(1, n_pages), 1)}% of packet)"
        for fk, cnt in sorted(kcounts.items(), key=lambda x: (-x[1], x[0]))
    ) or "• Standard Math Layout"

    page_detail_block = "\n".join(
        f"Page {pb['page_num']}: {pb['clean_title']} ({pb['format_kind']}, {pb['item_count']} problems)"
        for pb in page_breakdowns
    ) or "• No worksheet pages detected."

    clue_block = f"\nSAMPLE CLUES:\n" + "\n".join(f"  - {c}" for c in sample_clues) + "\n" if sample_clues else ""
    ak_line = f"• Complete {n_pages}-Page Answer Key included" if has_ak else "• Student worksheet packet"
    sub_area_summary = ", ".join(picked_names)

    auto_desc = (
        f"====================================================\n"
        f"HAPPY PAWS LEARNING — DETAILED WORKSHEET PACKET GUIDE\n"
        f"====================================================\n"
        f"• Grade Level: {g_tag} ({cfg.grade_level})\n"
        f"• Difficulty Level: {diff_lbl}\n"
        f"• Total Student Pages: {n_pages}\n"
        f"• Total Problems Across Packet: {total_items}\n"
        f"• Page Ordering Mode: {order_mode}\n"
        f"• Print Mode: {mode_lbl}\n"
        f"• Visual Frame Style: {frame_lbl} | Font: {font_lbl}\n"
        f"• Packet Seed ID: {seed_val}\n"
        f"• TpT Math Sub Areas (Max 3): {sub_area_summary}\n\n"
        f"PROBLEM FORMAT BREAKDOWN:\n{format_summary_block}\n{clue_block}\n"
        f"PAGE-BY-PAGE CONTENTS:\n{page_detail_block}\n\n"
        f"WHAT IS INCLUDED:\n• {n_pages} Printable US Letter (8.5\" x 11\") Pages\n{ak_line}\n"
        f"Thank you for supporting Happy Paws Learning!"
    )

    return {
        "subject_areas": picked_names,
        "analysis": {"details": picked_details, "scan": scan},
        "title": (getattr(listing_plan, "title", "") or auto_title).strip()[:100],
        "tags": (getattr(listing_plan, "tags", "") or auto_tags).strip(),
        "description": (getattr(listing_plan, "description", "") or auto_desc).strip(),
    }


def _fallback_listing_kit(cfg, pages):
    meta = _analyze_tpt_listing_metadata(cfg, pages, None)
    return {
        "subject_areas": meta["subject_areas"],
        "title": meta["title"],
        "tags": meta["tags"],
        "description": meta["description"],
    }


def _fallback_zip(full_pdf, preview_pdf, cover_png, preview_pngs, listing_dict, seed_val):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(f"worksheets_seed_{seed_val}.pdf", full_pdf or b"")
        zf.writestr("tpt_preview_4_pages.pdf", preview_pdf or b"")
        zf.writestr("cover_1x1_square.png", cover_png or b"")
        zf.writestr("tpt_listing.json", json.dumps(listing_dict, ensure_ascii=False, indent=2))
        txt_summary = (
            f"MATH SUB AREAS (Max 3):\n{', '.join(listing_dict.get('subject_areas', []))}\n\n"
            f"TITLE:\n{listing_dict.get('title', '')}\n\n"
            f"TAGS:\n{listing_dict.get('tags', '')}\n\n"
            f"DESCRIPTION:\n{listing_dict.get('description', '')}\n"
        )
        zf.writestr("tpt_listing_copy_paste.txt", txt_summary)
    return buf.getvalue()


get_topics_for_grade = _wg("get_topics_for_grade", _fallback_get_topics_for_grade)
discover_available_fonts = _wg("discover_available_fonts", _fallback_discover_fonts)
scan_categorized_images = _wg("scan_categorized_images", _fallback_scan_images)
rebind_page_to_categories = _wg("rebind_page_to_categories", _fallback_rebind)
_wg_apply_real_patch = _wg("apply_real_patch_to_pages", _fallback_patch)
build_tpt_listing_kit = _wg("build_tpt_listing_kit", _fallback_listing_kit)
build_zip_bundle = _wg("build_zip_bundle", _fallback_zip)
_wg_generate_packet_data = _wg("generate_packet_data")
_wg_render_pdf_from_pages = _wg("render_pdf_from_pages")
select_4_preview_pages = _wg("select_4_preview_pages", lambda pages: [1, 2, 3, 4][: len(pages)])


def apply_real_patch_to_pages(pages, p_target, i_target, act_choice, txt_in, n1_in, n2_in, cfg, categories_map):
    if callable(_wg_apply_real_patch):
        try:
            return _wg_apply_real_patch(pages, p_target, i_target, act_choice, txt_in, n1_in, n2_in, cfg, categories_map)
        except TypeError:
            try:
                return _wg_apply_real_patch(pages, p_target, i_target, act_choice, txt_in, n1_in, n2_in)
            except Exception:
                pass
        except Exception:
            pass
    return _fallback_patch(pages, p_target, i_target, act_choice, txt_in, n1_in, n2_in, cfg, categories_map)


def _randomize_images_across_pages(pages_list, categories_map, selected_categories, seed_salt: int):
    rng = random.Random(int(seed_salt))
    pool = []
    cats = selected_categories or list(categories_map.keys())
    for c in cats:
        for p in categories_map.get(c, []):
            pool.append((p.stem, str(p)))
    if not pool:
        for c, plist in categories_map.items():
            for p in plist:
                pool.append((p.stem, str(p)))
    if not pool:
        return pages_list

    for p in pages_list:
        rng.shuffle(pool)
        try:
            p.badge_src = pool[0]
        except Exception:
            pass
        for idx_i, it in enumerate(getattr(p, "items", [])):
            if not isinstance(it, dict):
                continue
            s1 = pool[idx_i % len(pool)]
            s2 = pool[(idx_i + 1) % len(pool)]
            s3 = pool[(idx_i + 2) % len(pool)]
            if "src" in it:
                it["src"] = s1
            if "left_src" in it:
                it["left_src"] = s1
            if "right_src" in it:
                it["right_src"] = s1 if getattr(p, "format_kind", "") == "sub_row" else s2
            if getattr(p, "format_kind", "") == "pattern_abc":
                ptype = idx_i % 3
                seq, correct = ([s1, s2, s1, s2], s1) if ptype == 0 else ([s1, s1, s2, s1], s1) if ptype == 1 else ([s1, s2, s2, s1], s2)
                choices = [s1, s2, s3]
                rng.shuffle(choices)
                c_idx = choices.index(correct)
                it["seq"] = seq
                it["choices"] = choices
                it["correct_idx"] = c_idx
                it["answer"] = f"{['A', 'B', 'C'][c_idx]} ({str(correct[0])[:8]})"
    return pages_list


def generate_packet_data(cfg, categories_map):
    salt = int(getattr(cfg, "seed", _generate_fresh_seed()))
    v_off = int(getattr(cfg, "variant_offset", 0) or 0)
    res = None
    if callable(_wg_generate_packet_data):
        try:
            sig_params = inspect.signature(_wg_generate_packet_data).parameters
            res = _wg_generate_packet_data(cfg, categories_map, variant_offset=v_off) if "variant_offset" in sig_params else _wg_generate_packet_data(cfg, categories_map)
        except Exception:
            res = None
    if not res:
        res = _fallback_generate_packet_data(cfg, categories_map)
    return _randomize_images_across_pages(res, categories_map, getattr(cfg, "selected_categories", []), salt + v_off * 101)


def render_pdf_from_pages(pages, cfg, custom_font_path=None, page_subset=None, include_answer_key=True):
    mode = getattr(cfg, "print_mode", PRINT_MODE_COLOR)
    prepared_pages = apply_print_mode_to_pages(pages, mode)
    if callable(_wg_render_pdf_from_pages):
        try:
            pdf_b = _wg_render_pdf_from_pages(
                prepared_pages,
                cfg,
                custom_font_path=custom_font_path,
                page_subset=page_subset,
                include_answer_key=include_answer_key,
            )
            if pdf_b:
                return pdf_b
        except Exception:
            pass
    return _fallback_render_pdf(
        prepared_pages,
        cfg,
        custom_font_path=custom_font_path,
        page_subset=page_subset,
        include_answer_key=include_answer_key,
    )


UPLOAD_TEMP_DIR = Path(tempfile.gettempdir()) / "happy_paws_uploads"
UPLOAD_TEMP_DIR.mkdir(parents=True, exist_ok=True)
PERSISTENT_CAT_ROOT = Path(tempfile.gettempdir()) / "happy_paws_persistent_categories"
PERSISTENT_CAT_ROOT.mkdir(parents=True, exist_ok=True)
PERSISTENT_CAT_META_FILE = PERSISTENT_CAT_ROOT / "categories_meta.json"
PERSISTENT_LOGO_DIR = Path(tempfile.gettempdir()) / "happy_paws_persistent_logo"
PERSISTENT_LOGO_DIR.mkdir(parents=True, exist_ok=True)
PERSISTENT_LOGO_FILE = PERSISTENT_LOGO_DIR / "active_logo.png"
FONT_CACHE_DIR = Path(tempfile.gettempdir()) / "happy_paws_tpt_fonts"
FONT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
PERSIST_STATE_FILE = Path(tempfile.gettempdir()) / "happy_paws_persisted_session.json"

DEFAULT_LOGO_CANDIDATES = [
    Path("31154102_2.jpg"),
    Path("31154102.jpg"),
    Path("assets/31154102_2.jpg"),
    Path("assets/31154102.jpg"),
    Path("assets/happy_paws_logo.png"),
    Path("assets/logo.png"),
    Path("logo.png"),
]

TPT_15_FONTS: list[tuple[str, str]] = [
    ("✨ Fredoka (TpT Cute Rounded)", "Fredoka:wght@700"),
    ("✨ Baloo 2 (TpT Playful Kids)", "Baloo+2:wght@700"),
    ("✨ Nunito (TpT Friendly Clean)", "Nunito:wght@800"),
    ("✨ Quicksand (TpT Soft Modern)", "Quicksand:wght@700"),
    ("✨ Patrick Hand (TpT Handwriting)", "Patrick+Hand"),
    ("✨ Comfortaa (TpT Bubble Round)", "Comfortaa:wght@700"),
    ("✨ Indie Flower (TpT Sketchy Fun)", "Indie+Flower"),
    ("✨ Caveat (TpT Marker Note)", "Caveat:wght@700"),
    ("✨ Chewy (TpT Bold Cartoon)", "Chewy"),
    ("✨ Gloria Hallelujah (TpT Classroom)", "Gloria+Hallelujah"),
    ("✨ Bubblegum Sans (TpT Comic Fun)", "Bubblegum+Sans"),
    ("✨ Shadows Into Light (TpT Neat Print)", "Shadows+Into+Light"),
    ("✨ Luckiest Guy (TpT Bold Display)", "Luckiest+Guy"),
    ("✨ Comic Neue (TpT Friendly Bold)", "Comic+Neue:wght@700"),
    ("✨ Sour Gummy (TpT Sweet Primary)", "Sour+Gummy:wght@700"),
]


def _load_persisted_state() -> dict:
    try:
        if PERSIST_STATE_FILE.exists():
            data = json.loads(PERSIST_STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _save_persisted_state(updates: dict):
    try:
        cur = _load_persisted_state()
        cur.update(updates)
        PERSIST_STATE_FILE.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _save_persistent_logo_bytes(raw_bytes: bytes) -> bool:
    try:
        with Image.open(io.BytesIO(raw_bytes)) as im:
            im.verify()
        PERSISTENT_LOGO_DIR.mkdir(parents=True, exist_ok=True)
        PERSISTENT_LOGO_FILE.write_bytes(bytes(raw_bytes))
        _save_persisted_state({
            "logo_removed": False,
            "logo_b64": base64.b64encode(bytes(raw_bytes)).decode("ascii"),
        })
        return True
    except Exception:
        return False


def _clear_persistent_logo():
    try:
        if PERSISTENT_LOGO_FILE.exists():
            PERSISTENT_LOGO_FILE.unlink()
    except Exception:
        pass
    _save_persisted_state({"logo_removed": True, "logo_b64": ""})


def _load_persistent_logo_bytes() -> bytes | None:
    persisted = _load_persisted_state()
    if persisted.get("logo_removed") is True:
        return None
    try:
        if PERSISTENT_LOGO_FILE.exists() and PERSISTENT_LOGO_FILE.stat().st_size > 100:
            return PERSISTENT_LOGO_FILE.read_bytes()
    except Exception:
        pass
    b64_str = str(persisted.get("logo_b64") or "").strip()
    if b64_str:
        try:
            decoded = base64.b64decode(b64_str.encode("ascii"))
            if len(decoded) > 100:
                PERSISTENT_LOGO_DIR.mkdir(parents=True, exist_ok=True)
                PERSISTENT_LOGO_FILE.write_bytes(decoded)
                return decoded
        except Exception:
            pass
    for cand in DEFAULT_LOGO_CANDIDATES:
        try:
            if cand.exists() and cand.is_file():
                data = cand.read_bytes()
                if len(data) > 100:
                    _save_persistent_logo_bytes(data)
                    return data
        except Exception:
            continue
    return None


def _load_persistent_categories_meta() -> dict[str, str]:
    out: dict[str, str] = {}
    try:
        if PERSISTENT_CAT_META_FILE.exists():
            raw = json.loads(PERSISTENT_CAT_META_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for cname, dpath in raw.items():
                    dp = Path(str(dpath))
                    dp.mkdir(parents=True, exist_ok=True)
                    out[str(cname)] = str(dp)
    except Exception:
        pass
    for sub in sorted(PERSISTENT_CAT_ROOT.iterdir()) if PERSISTENT_CAT_ROOT.exists() else []:
        if sub.is_dir() and sub.name.startswith("cat_"):
            cname = sub.name[4:].replace("_", " ").strip() or sub.name
            if cname not in out:
                out[cname] = str(sub)
    return out


def _save_persistent_categories_meta(cat_map: dict[str, str]):
    try:
        PERSISTENT_CAT_ROOT.mkdir(parents=True, exist_ok=True)
        PERSISTENT_CAT_META_FILE.write_text(json.dumps(cat_map, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _create_persistent_category(cat_name: str) -> tuple[bool, str]:
    clean_name = re.sub(r"\s+", " ", (cat_name or "").strip())
    if not clean_name:
        return False, "กรุณาพิมพ์ชื่อหมวดหมู่ก่อนกดเพิ่ม"
    meta = _load_persistent_categories_meta()
    if clean_name in meta:
        return True, f"มีหมวดหมู่ '{clean_name}' อยู่แล้ว เลือกอัปโหลดรูปได้เลย"
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", clean_name).strip("_") or "custom"
    folder = PERSISTENT_CAT_ROOT / f"cat_{slug}"
    folder.mkdir(parents=True, exist_ok=True)
    meta[clean_name] = str(folder)
    _save_persistent_categories_meta(meta)
    return True, f"เพิ่มหมวดหมู่ '{clean_name}' และบันทึกถาวรเรียบร้อยแล้ว"


def _save_files_to_persistent_category(uploaded_files, cat_name: str) -> int:
    if not uploaded_files or not cat_name:
        return 0
    meta = _load_persistent_categories_meta()
    if cat_name not in meta:
        _create_persistent_category(cat_name)
        meta = _load_persistent_categories_meta()
    target_dir = Path(meta[cat_name])
    target_dir.mkdir(parents=True, exist_ok=True)
    saved_n = 0
    for uf in uploaded_files:
        safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", uf.name)
        (target_dir / safe_name).write_bytes(uf.getvalue())
        saved_n += 1
    return saved_n


def _load_bold_font(font_path: Path | None, size: int):
    candidates = []
    if font_path and Path(font_path).exists():
        candidates.append(str(font_path))
    for sys_p in [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ]:
        if Path(sys_p).exists():
            candidates.append(sys_p)
    for fp in candidates:
        try:
            return ImageFont.truetype(fp, size=max(16, int(size)))
        except Exception:
            continue
    return ImageFont.load_default()


def _draw_outlined_text(draw, xy, text, font, fill=(255, 255, 255), stroke_fill=(24, 48, 92), stroke_width=5):
    x, y = xy
    if stroke_width > 0:
        for dx in range(-stroke_width, stroke_width + 1):
            for dy in range(-stroke_width, stroke_width + 1):
                if dx == 0 and dy == 0:
                    continue
                if dx * dx + dy * dy <= stroke_width * stroke_width + 1:
                    draw.text((x + dx, y + dy), text, font=font, fill=stroke_fill)
    draw.text((x, y), text, font=font, fill=fill)


def _paste_circular_logo(canvas, logo_bytes, cx, cy, diameter=98, border_rgb=(20, 46, 96)) -> bool:
    if not isinstance(logo_bytes, (bytes, bytearray)) or len(logo_bytes) <= 100:
        return False
    try:
        with Image.open(io.BytesIO(bytes(logo_bytes))) as im:
            rgba = im.convert("RGBA")
        iw, ih = rgba.size
        side = min(iw, ih)
        sq = rgba.crop(((iw - side) // 2, (ih - side) // 2, (iw + side) // 2, (ih + side) // 2)).resize(
            (diameter, diameter), Image.Resampling.LANCZOS
        )
        mask = Image.new("L", (diameter, diameter), 0)
        ImageDraw.Draw(mask).ellipse([0, 0, diameter - 1, diameter - 1], fill=255)
        badge_bg = Image.new("RGBA", (diameter, diameter), (255, 255, 255, 255))
        badge_bg.paste(sq, (0, 0), sq)
        badge_bg.putalpha(mask)

        x0, y0 = cx - diameter // 2, cy - diameter // 2
        shadow_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(shadow_layer)
        sdraw.ellipse([x0 - 4, y0 + 2, x0 + diameter + 4, y0 + diameter + 8], fill=(15, 23, 42, 55))
        sdraw.ellipse([x0 - 5, y0 - 5, x0 + diameter + 5, y0 + diameter + 5], fill=(255, 255, 255, 255), outline=(*border_rgb, 255), width=5)
        canvas.alpha_composite(shadow_layer)
        canvas.alpha_composite(badge_bg, (x0, y0))
        return True
    except Exception:
        return False


def _render_bold_tpt_cover_png(
    cover_plan: CoverDesignPlan,
    preview_pngs: list[tuple[int, bytes]],
    font_path: Path | None = None,
    total_pages_count: int = 25,
    headline_scale: float = 1.15,
    subheadline_scale: float = 1.1,
    size_px: int = 1200,
    logo_bytes: bytes | None = None,
    print_mode: str = PRINT_MODE_COLOR,
) -> bytes:
    w = h = int(size_px)
    canvas = Image.new("RGBA", (w, h), (222, 245, 255, 255))
    draw = ImageDraw.Draw(canvas)

    bw = is_bw_mode(print_mode)
    top_c = (242, 244, 248) if bw else (getattr(cover_plan, "bg_top_rgb", None) or (214, 243, 255))
    bot_c = (255, 255, 255) if bw else (getattr(cover_plan, "bg_bot_rgb", None) or (255, 246, 224))
    acc_c = (17, 24, 39) if bw else (getattr(cover_plan, "accent_rgb", None) or (20, 110, 150))

    for y in range(h):
        t = y / max(1, h - 1)
        r = int(top_c[0] * (1 - t) + bot_c[0] * t)
        g = int(top_c[1] * (1 - t) + bot_c[1] * t)
        b = int(top_c[2] * (1 - t) + bot_c[2] * t)
        draw.line([(0, y), (w, y)], fill=(r, g, b, 255))

    pad = 32
    draw.rounded_rectangle([pad, pad, w - pad, h - pad], radius=46, fill=(255, 255, 255, 228), outline=(*acc_c, 255), width=10)

    h1_size = int(84 * headline_scale)
    h2_size = int(38 * subheadline_scale)
    font_h1 = _load_bold_font(font_path, h1_size)
    font_h2 = _load_bold_font(font_path, h2_size)
    font_noprep = _load_bold_font(font_path, 38)
    font_pages = _load_bold_font(font_path, 42)
    font_brand = _load_bold_font(font_path, 44)

    headline_txt = str(getattr(cover_plan, "headline", "KINDERGARTEN MATH") or "KINDERGARTEN MATH").upper()
    sub_txt = str(getattr(cover_plan, "subheadline", "US Curriculum • Medium") or "US Curriculum • Medium")
    noprep_txt = str(getattr(cover_plan, "badge_text", "NO PREP PRINTABLE") or "NO PREP PRINTABLE").upper()
    pages_txt = f"{int(total_pages_count)} PAGES"
    brand_txt = "Happy Paws Learning"

    while getattr(font_h1, "size", h1_size) > 46:
        bbox = draw.textbbox((0, 0), headline_txt, font=font_h1)
        if (bbox[2] - bbox[0]) <= (w - 150):
            break
        font_h1 = _load_bold_font(font_path, int(getattr(font_h1, "size", h1_size) * 0.9))

    h1_x, h1_y = 70, 50
    _draw_outlined_text(
        draw, (h1_x, h1_y), headline_txt, font=font_h1,
        fill=(255, 255, 255) if bw else (255, 214, 46, 255),
        stroke_fill=(17, 24, 39, 255) if bw else (20, 46, 96, 255),
        stroke_width=7,
    )
    h1_box = draw.textbbox((h1_x, h1_y), headline_txt, font=font_h1)

    h2_x, h2_y = 74, int(h1_box[3]) + 16
    _draw_outlined_text(
        draw, (h2_x, h2_y), sub_txt, font=font_h2,
        fill=(17, 24, 39, 255) if bw else (255, 255, 255, 255),
        stroke_fill=(255, 255, 255, 255) if bw else (30, 68, 122, 255),
        stroke_width=5,
    )
    h2_box = draw.textbbox((h2_x, h2_y), sub_txt, font=font_h2)

    bar_y0 = max(225, int(h2_box[3]) + 16)
    bar_y1 = bar_y0 + 70
    draw.rounded_rectangle([70, bar_y0, 742, bar_y1], radius=18, fill=(31, 41, 55, 255) if bw else (255, 86, 86, 255), outline=(255, 255, 255, 255), width=5)
    nb = draw.textbbox((0, 0), noprep_txt, font=font_noprep)
    draw.text((70 + (742 - 70 - (nb[2] - nb[0])) // 2, bar_y0 + (bar_y1 - bar_y0 - (nb[3] - nb[1])) // 2 - 3), noprep_txt, font=font_noprep, fill=(255, 255, 255, 255))

    draw.rounded_rectangle([764, bar_y0, w - 70, bar_y1], radius=18, fill=(75, 85, 99, 255) if bw else (22, 163, 74, 255), outline=(255, 255, 255, 255), width=5)
    pb = draw.textbbox((0, 0), pages_txt, font=font_pages)
    draw.text((764 + ((w - 70) - 764 - (pb[2] - pb[0])) // 2, bar_y0 + (bar_y1 - bar_y0 - (pb[3] - pb[1])) // 2 - 4), pages_txt, font=font_pages, fill=(255, 255, 255, 255))

    footer_x0, footer_x1, footer_y0, footer_y1 = 185, w - 185, 1024, 1144
    footer_w, footer_h = footer_x1 - footer_x0, footer_y1 - footer_y0
    draw.rounded_rectangle([footer_x0, footer_y0, footer_x1, footer_y1], radius=26, fill=(255, 252, 240, 248), outline=(17, 24, 39, 255) if bw else (20, 46, 96, 255), width=5)

    logo_diam, gap_between = 88, 20
    has_raw_logo = isinstance(logo_bytes, (bytes, bytearray)) and len(logo_bytes) > 100
    max_text_w = (footer_w - 60 - (logo_diam + gap_between)) if has_raw_logo else (footer_w - 60)
    while getattr(font_brand, "size", 44) > 26:
        bb = draw.textbbox((0, 0), brand_txt, font=font_brand)
        if (bb[2] - bb[0]) <= max_text_w:
            break
        font_brand = _load_bold_font(font_path, int(getattr(font_brand, "size", 44) * 0.92))

    bb = draw.textbbox((0, 0), brand_txt, font=font_brand)
    brand_w, brand_h = bb[2] - bb[0], bb[3] - bb[1]
    group_w = brand_w + gap_between + logo_diam if has_raw_logo else brand_w
    brand_x = footer_x0 + (footer_w - group_w) // 2
    brand_y = footer_y0 + (footer_h - brand_h) // 2 - 3
    _draw_outlined_text(draw, (brand_x, brand_y), brand_txt, font=font_brand, fill=(17, 24, 39, 255), stroke_fill=(255, 255, 255, 255), stroke_width=4)
    if has_raw_logo:
        _paste_circular_logo(canvas, logo_bytes, cx=brand_x + brand_w + gap_between + (logo_diam // 2), cy=footer_y0 + footer_h // 2, diameter=logo_diam)

    letter_ratio = 8.5 / 11.0
    back_h = max(560, min(610, (footer_y0 - 22) - (bar_y1 + 40)))
    back_w = int(back_h * letter_ratio)
    back_y0, back_y1 = bar_y1 + 36, bar_y1 + 36 + back_h

    back_slots = [
        (74, back_y0, 74 + back_w, back_y1, "PAGE 1", 5),
        (w - 74 - back_w, back_y0, w - 74, back_y1, "PAGE 2", 5),
    ]
    for idx, (x0, y0, x1, y1, fallback_lbl, b_w) in enumerate(back_slots):
        draw.rounded_rectangle([x0 - 5, y0 + 5, x1 + 5, y1 + 5], radius=18, fill=(15, 23, 42, 45))
        draw.rounded_rectangle([x0, y0, x1, y1], radius=16, fill=(255, 255, 255, 255), outline=(17, 24, 39, 255) if bw else (51, 85, 135, 255), width=b_w)
        placed = False
        if idx < len(preview_pngs):
            try:
                p_im = Image.open(io.BytesIO(preview_pngs[idx][1])).convert("RGBA")
                canvas.alpha_composite(p_im.resize((x1 - x0 - 12, y1 - y0 - 12), Image.Resampling.LANCZOS), (x0 + 6, y0 + 6))
                placed = True
            except Exception:
                placed = False
        if not placed:
            f_s = _load_bold_font(font_path, 34)
            sb = draw.textbbox((0, 0), fallback_lbl, font=f_s)
            draw.text((x0 + ((x1 - x0) - (sb[2] - sb[0])) // 2, y0 + ((y1 - y0) - (sb[3] - sb[1])) // 2), fallback_lbl, font=f_s, fill=(51, 85, 135, 255))

    hero_h = back_h + 24
    hero_w = int(hero_h * letter_ratio)
    hero_x0, hero_x1 = (w - hero_w) // 2, (w + hero_w) // 2
    hero_y0, hero_y1 = back_y0 - 22, back_y0 - 22 + hero_h
    draw.rounded_rectangle([hero_x0 - 8, hero_y0 + 10, hero_x1 + 8, hero_y1 + 12], radius=22, fill=(15, 23, 42, 85))
    draw.rounded_rectangle([hero_x0 - 6, hero_y0 - 6, hero_x1 + 6, hero_y1 + 6], radius=20, fill=(243, 244, 246, 255) if bw else (255, 214, 46, 255), outline=(17, 24, 39, 255) if bw else (20, 46, 96, 255), width=7)
    if len(preview_pngs) >= 3:
        try:
            h_im = Image.open(io.BytesIO(preview_pngs[2][1])).convert("RGBA")
            canvas.alpha_composite(h_im.resize((hero_w - 14, hero_h - 14), Image.Resampling.LANCZOS), (hero_x0 + 7, hero_y0 + 7))
        except Exception:
            pass

    out_buf = io.BytesIO()
    rgb_img = canvas.convert("RGB")
    if bw:
        raw_bw = image_bytes_to_bw_line_art(rgb_img_to_bytes := (lambda img: (b := io.BytesIO(), img.save(b, format="PNG"), b.getvalue())[2])(rgb_img), threshold=215)
        return raw_bw
    rgb_img.save(out_buf, format="PNG")
    return out_buf.getvalue()


def _generate_real_ai_cover_image(
    cfg,
    cover_plan: CoverDesignPlan,
    api_key: str,
    model_name: str,
    custom_prompt: str = "",
    mascot_img_bytes: bytes | None = None,
    font_path: Path | None = None,
    logo_bytes: bytes | None = None,
    print_mode: str = PRINT_MODE_COLOR,
) -> tuple[bytes | None, str]:
    local_plan = copy.deepcopy(cover_plan)
    if custom_prompt and custom_prompt.strip():
        local_plan.subheadline = custom_prompt.strip()[:48]
    active_model = normalize_gemini_model(model_name or get_primary_model())
    local_plan.source = f"Gemini Free Mode ({active_model} • {print_mode})"

    preview_list: list[tuple[int, bytes]] = []
    cur_art = st.session_state.get("std_artifacts")
    if isinstance(cur_art, dict) and cur_art.get("preview_pngs"):
        preview_list = list(cur_art["preview_pngs"])[:3]

    pages_now = st.session_state.get("std_pages_data") or []
    pages_cnt = len(pages_now) if pages_now else int(getattr(cfg, "total_pages", 25))
    effective_logo = logo_bytes if logo_bytes is not None else mascot_img_bytes

    rendered_png = _render_bold_tpt_cover_png(
        cover_plan=local_plan,
        preview_pngs=preview_list,
        font_path=font_path,
        total_pages_count=pages_cnt,
        headline_scale=float(st.session_state.get("cover_headline_scale", 1.15)),
        subheadline_scale=float(st.session_state.get("cover_subheadline_scale", 1.1)),
        size_px=1200,
        logo_bytes=effective_logo,
        print_mode=print_mode,
    )
    return rendered_png, f"สร้างภาพปก 1:1 สำเร็จ ({print_mode} • {pages_cnt} PAGES)"


def _ensure_valid_image_bytes(
    raw_bytes,
    fallback_title: str = "KINDERGARTEN MATH",
    fallback_sub: str = "US Curriculum • Medium",
    font_path: Path | None = None,
    logo_bytes: bytes | None = None,
    print_mode: str = PRINT_MODE_COLOR,
) -> bytes:
    if isinstance(raw_bytes, (bytes, bytearray)) and len(raw_bytes) > 100:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as im:
                im.verify()
            data = bytes(raw_bytes)
            return image_bytes_to_bw_line_art(data, threshold=215) if is_bw_mode(print_mode) else data
        except Exception:
            pass
    return _render_bold_tpt_cover_png(
        CoverDesignPlan(headline=fallback_title, subheadline=fallback_sub),
        preview_pngs=[],
        font_path=font_path,
        logo_bytes=logo_bytes,
        print_mode=print_mode,
    )


def _download_tpt_font_ttf(label: str, css_family: str) -> Path | None:
    try:
        safe_stem = re.sub(r"[^A-Za-z0-9_-]+", "_", label).strip("_") or "tpt_font"
        dest = FONT_CACHE_DIR / f"{safe_stem}.ttf"
        if dest.exists() and dest.stat().st_size > 8000:
            return dest
        css_url = f"https://fonts.googleapis.com/css2?family={css_family}&display=swap"
        resp = requests.get(css_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=8)
        if resp.status_code != 200:
            return None
        ttf_url = None
        for line in resp.text.splitlines():
            if "src:" in line and "https://fonts.gstatic.com/" in line:
                start = line.find("https://fonts.gstatic.com/")
                end = line.find(")", start)
                if start != -1 and end != -1:
                    ttf_url = line[start:end].strip("'\"")
                    break
        if not ttf_url:
            return None
        f_resp = requests.get(ttf_url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        if f_resp.status_code == 200 and len(f_resp.content) > 8000:
            dest.write_bytes(f_resp.content)
            return dest
    except Exception:
        return None
    return None


@st.cache_data(show_spinner=False)
def _prepare_tpt_15_fonts_cached() -> dict[str, str]:
    ready: dict[str, str] = {}
    local_fonts = discover_available_fonts()
    local_norm = {re.sub(r"[^a-z0-9]+", "", k.lower()): v for k, v in local_fonts.items()}
    for label, css_fam in TPT_15_FONTS:
        fam_key = re.sub(r"[^a-z0-9]+", "", css_fam.split(":")[0].lower())
        matched = next((npath for nk, npath in local_norm.items() if fam_key and fam_key in nk and Path(npath).exists()), None)
        if matched:
            ready[label] = matched
            continue
        dl = _download_tpt_font_ttf(label, css_fam)
        if dl and dl.exists():
            ready[label] = str(dl)
    return ready


def _resolve_font_override(font_choice: str, custom_font_path: Path | None, tpt_ready_map: dict[str, str]) -> Path | None:
    if custom_font_path and Path(custom_font_path).exists():
        return Path(custom_font_path)
    if font_choice in tpt_ready_map and Path(tpt_ready_map[font_choice]).exists():
        return Path(tpt_ready_map[font_choice])
    for lbl, css_fam in TPT_15_FONTS:
        if lbl == font_choice:
            dl = _download_tpt_font_ttf(lbl, css_fam)
            if dl and dl.exists():
                return dl
    return None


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
    print_mode: str = PRINT_MODE_COLOR,
) -> list[tuple[int, bytes]]:
    if not fitz or not pdf_bytes:
        return []
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception:
        return []
    out: list[tuple[int, bytes]] = []
    mat = fitz.Matrix(zoom, zoom)
    total = len(doc)
    indices = page_indices if page_indices is not None else list(range(total))
    for idx in indices:
        if 0 <= idx < total:
            pix = doc[idx].get_pixmap(matrix=mat, alpha=False)
            out.append((idx + 1, _ensure_valid_image_bytes(pix.tobytes("png"), fallback_title=f"Page {idx + 1}", print_mode=print_mode)))
    doc.close()
    return out


def _get_secret(key: str, default: str = "") -> str:
    try:
        if key in st.secrets:
            return str(st.secrets[key])
    except Exception:
        pass
    return os.environ.get(key, default)


def _get_github_manager(folder: str = "assets/animals") -> GitHubImageManager | None:
    token = _get_secret("GITHUB_TOKEN", "").strip()
    repo = _get_secret("GITHUB_REPO", "").strip()
    branch = _get_secret("GITHUB_BRANCH", "main").strip() or "main"
    if not token or not repo:
        return None
    mgr = GitHubImageManager(token=token, repo=repo, branch=branch)
    mgr.base_folder = (folder or "").strip("/")
    return mgr


def _gh_folder_path(mgr: GitHubImageManager, folder: str | None = None) -> str:
    return str((getattr(mgr, "base_folder", "") if folder is None else folder) or "").strip("/")


def _gh_join_path(folder: str, filename: str) -> str:
    clean_folder = str(folder or "").strip("/")
    clean_name = str(filename or "").strip().lstrip("/")
    return f"{clean_folder}/{clean_name}" if clean_folder else clean_name


def _build_safe_config(**kwargs):
    try:
        valid_keys = set(inspect.signature(WorksheetConfig).parameters.keys())
        filtered = {k: v for k, v in kwargs.items() if k in valid_keys}
        cfg_obj = WorksheetConfig(**filtered)
    except Exception:
        cfg_obj = _FallbackConfig()
    for k, v in kwargs.items():
        try:
            setattr(cfg_obj, k, v)
        except Exception:
            pass
    return cfg_obj


def _item_sig(page_kind: str, item: dict) -> str:
    if "count" in item and page_kind in ("count_box", "match_num", "prek_spot_count", "g1_tenframe_count"):
        return f"{page_kind}:cnt={item.get('count')}:src={item.get('src', ('', ''))[0]}"
    if "left_n" in item and "right_n" in item:
        return f"{page_kind}:{item.get('op_sym', item.get('kind', ''))}:{item.get('left_n')}:{item.get('right_n')}"
    if "tokens" in item and isinstance(item["tokens"], list):
        tok_str = " ".join(str(v) for _, v in item["tokens"] if str(v).strip())
        return f"{page_kind}:tok={tok_str}:ans={item.get('answer', '')}"
    if "seq" in item and isinstance(item["seq"], list):
        seq_str = ",".join((s[0] if isinstance(s, (list, tuple)) else str(s)) for s in item["seq"])
        return f"{page_kind}:seq={seq_str}:ans={item.get('answer', '')}"
    compact = {
        k: (str(v)[:60] if not isinstance(v, (dict, list)) else str(v)[:100])
        for k, v in sorted(item.items())
        if k != "idx"
    }
    return f"{page_kind}:raw={json.dumps(compact, ensure_ascii=False, sort_keys=True)}"


def _mutate_item_non_duplicate(page, item, cfg, rng, forbidden_in_page, forbidden_global, attempt_salt=1):
    grade_tag = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])["grade_tag"]
    max_num = 5 if grade_tag == "Pre-K" else (10 if grade_tag == "Kindergarten" else 25)
    kind = str(getattr(page, "format_kind", "add_row"))
    best_cand = copy.deepcopy(item)

    for allow_global_dup in (False, True):
        for _ in range(220):
            cand = copy.deepcopy(item)
            if "count" in cand and kind in ("count_box", "match_num", "prek_spot_count", "g1_tenframe_count"):
                new_cnt = rng.randint(1, max_num)
                cand["count"] = new_cnt
                cand["answer"] = str(new_cnt)
            elif "left_n" in cand and "right_n" in cand:
                op = str(cand.get("op_sym", "+"))
                if op == "-":
                    hi = rng.randint(3, max(5, max_num))
                    lo = rng.randint(1, max(1, hi - 1))
                    cand["left_n"], cand["right_n"], cand["answer"] = hi, lo, str(hi - lo)
                elif op == "+":
                    a = rng.randint(1, max(1, max_num - 1))
                    b = rng.randint(1, max(1, max_num - a))
                    cand["left_n"], cand["right_n"], cand["answer"] = a, b, str(a + b)
                else:
                    a = rng.randint(1, max_num)
                    b = rng.randint(1, max_num)
                    cand["left_n"], cand["right_n"] = a, b
                    if kind == "compare_sym":
                        cand["answer"] = ">" if a > b else ("<" if a < b else "=")
                    elif kind in ("pick_max", "prek_more_less"):
                        ask_max = cand.get("ask_max", kind == "pick_max")
                        cand["answer"] = str(max(a, b) if ask_max else min(a, b))
                    elif kind == "pick_min":
                        cand["answer"] = str(min(a, b))
            best_cand = cand
            sig = _item_sig(kind, cand)
            g_sig = f"{kind}|{sig}"
            if sig not in forbidden_in_page and (allow_global_dup or g_sig not in forbidden_global):
                return cand, True
    return best_cand, True


def _count_duplicate_issues(pages: list) -> tuple[int, int]:
    within_page_dups = cross_page_dups = 0
    seen_all: set[str] = set()
    for p in pages:
        seen_in_page: set[str] = set()
        for it in getattr(p, "items", []):
            sig = _item_sig(p.format_kind, it)
            if sig in seen_in_page:
                within_page_dups += 1
            else:
                seen_in_page.add(sig)
            g_sig = f"{p.format_kind}|{sig}"
            if g_sig in seen_all:
                cross_page_dups += 1
            else:
                seen_all.add(g_sig)
    return within_page_dups, cross_page_dups


def _enforce_strict_dedup(pages: list, cfg, categories_map: dict[str, list[Path]], seed_val: int) -> tuple[list, int]:
    rng = random.Random(int(seed_val) + 9091)
    changed_count = 0
    for round_i in range(6):
        seen_global: set[str] = set()
        round_changes = 0
        for p in pages:
            seen_in_page: set[str] = set()
            for i, it in enumerate(getattr(p, "items", [])):
                sig = _item_sig(p.format_kind, it)
                g_sig = f"{p.format_kind}|{sig}"
                if sig in seen_in_page or g_sig in seen_global:
                    fixed_it, _ = _mutate_item_non_duplicate(p, it, cfg, rng, seen_in_page, seen_global, round_i + 1)
                    p.items[i] = fixed_it
                    round_changes += 1
                    changed_count += 1
                    sig = _item_sig(p.format_kind, fixed_it)
                    g_sig = f"{p.format_kind}|{sig}"
                seen_in_page.add(sig)
                seen_global.add(g_sig)
            if getattr(p, "format_kind", "") == "match_num" and getattr(p, "items", []):
                p.extra = p.extra if isinstance(p.extra, dict) else {}
                p.extra["right_nums"] = [it.get("count", idx + 1) for idx, it in enumerate(p.items)]
                rng.shuffle(p.extra["right_nums"])
        w_now, c_now = _count_duplicate_issues(pages)
        if (w_now == 0 and c_now == 0) or (round_changes == 0 and round_i >= 2):
            break
    return pages, changed_count


def _audit_packet_full(pages: list) -> dict:
    seen_all: set[str] = set()
    total_items = unique_items = within_page_dups = cross_page_dups = 0
    per_page_rows: list[dict] = []
    for p in pages:
        seen_in_page: set[str] = set()
        p_items = getattr(p, "items", []) or []
        p_w_dup = p_c_dup = 0
        for it in p_items:
            total_items += 1
            sig = _item_sig(p.format_kind, it)
            if sig in seen_in_page:
                within_page_dups += 1
                p_w_dup += 1
            else:
                seen_in_page.add(sig)
            g_sig = f"{p.format_kind}|{sig}"
            if g_sig in seen_all:
                cross_page_dups += 1
                p_c_dup += 1
            else:
                seen_all.add(g_sig)
                unique_items += 1
        per_page_rows.append({
            "หน้า": getattr(p, "page_num", 0),
            "หัวข้อ": getattr(p, "title", ""),
            "รูปแบบ": getattr(p, "format_kind", ""),
            "จำนวนข้อ": len(p_items),
            "ซ้ำในหน้า": p_w_dup,
            "ซ้ำข้ามหน้า": p_c_dup,
        })
    return {
        "total_pages": len(pages),
        "total_items": total_items,
        "unique_items": unique_items,
        "within_page_dups": within_page_dups,
        "cross_page_dups": cross_page_dups,
        "total_dups": within_page_dups + cross_page_dups,
        "per_page": per_page_rows,
    }


def _build_standard_artifacts(
    pages_data: list,
    cfg,
    effective_font_path: Path | None,
    include_answer_key: bool,
    categories_map: dict[str, list[Path]],
    seed_val: int,
    cover_plan: CoverDesignPlan,
    listing_plan: ListingDesignPlan,
    ai_cover_bytes: bytes | None = None,
    headline_scale: float = 1.15,
    subheadline_scale: float = 1.1,
    logo_bytes: bytes | None = None,
    print_mode: str = PRINT_MODE_COLOR,
) -> dict:
    full_pdf = render_pdf_from_pages(pages_data, cfg, custom_font_path=effective_font_path, include_answer_key=include_answer_key)
    ws_only_pdf = render_pdf_from_pages(pages_data, cfg, custom_font_path=effective_font_path, include_answer_key=False)
    preview_page_nums = select_4_preview_pages(pages_data)
    preview_pdf = render_pdf_from_pages(pages_data, cfg, custom_font_path=effective_font_path, page_subset=preview_page_nums, include_answer_key=False)

    cover_first_3 = _render_pdf_to_png_bytes_list(ws_only_pdf, zoom=1.2, page_indices=[0, 1, 2], print_mode=print_mode)
    if ai_cover_bytes:
        cover_png = _ensure_valid_image_bytes(ai_cover_bytes, font_path=effective_font_path, logo_bytes=logo_bytes, print_mode=print_mode)
    else:
        raw_cover = _render_bold_tpt_cover_png(
            cover_plan=cover_plan,
            preview_pngs=cover_first_3,
            font_path=effective_font_path,
            total_pages_count=len(pages_data),
            headline_scale=headline_scale,
            subheadline_scale=subheadline_scale,
            size_px=1200,
            logo_bytes=logo_bytes,
            print_mode=print_mode,
        )
        cover_png = _ensure_valid_image_bytes(
            raw_cover,
            fallback_title=getattr(cover_plan, "headline", "KINDERGARTEN MATH"),
            fallback_sub=getattr(cover_plan, "subheadline", "US Curriculum • Medium"),
            font_path=effective_font_path,
            logo_bytes=logo_bytes,
            print_mode=print_mode,
        )

    preview_pngs: list[tuple[int, bytes]] = []
    if fitz and ws_only_pdf:
        try:
            doc_full = fitz.open(stream=ws_only_pdf, filetype="pdf")
            for p_num in preview_page_nums:
                if 1 <= p_num <= len(doc_full):
                    pix = doc_full[p_num - 1].get_pixmap(matrix=fitz.Matrix(1.3, 1.3), alpha=False)
                    preview_pngs.append((p_num, _ensure_valid_image_bytes(pix.tobytes("png"), fallback_title=f"Page {p_num}", print_mode=print_mode)))
            doc_full.close()
        except Exception:
            preview_pngs = []
    preview_pngs = apply_print_mode_to_preview_pngs(preview_pngs, print_mode)

    tpt_meta_now = st.session_state.get("tpt_listing_meta") or _analyze_tpt_listing_metadata(cfg, pages_data, listing_plan)
    listing_dict = {
        "subject_areas": tpt_meta_now.get("subject_areas", ["Arithmetic"]),
        "title": getattr(listing_plan, "title", ""),
        "tags": getattr(listing_plan, "tags", ""),
        "description": getattr(listing_plan, "description", ""),
    }
    zip_bytes = build_zip_bundle(full_pdf, preview_pdf, cover_png, preview_pngs, listing_dict, int(seed_val))
    return {
        "full_pdf": full_pdf,
        "preview_pdf": preview_pdf,
        "preview_page_nums": preview_page_nums,
        "cover_png": cover_png,
        "preview_pngs": preview_pngs,
        "listing_kit": listing_dict,
        "zip_bytes": zip_bytes,
    }


persisted_init = _load_persisted_state()
secret_gemini_key = _get_secret("GEMINI_API_KEY", "").strip()
saved_gemini_key = str(persisted_init.get("gemini_api_key") or "").strip()
saved_gemini_model = normalize_gemini_model(str(persisted_init.get("gemini_model") or get_primary_model() or LATEST_GEMINI_MODEL).strip())
saved_gemini_ok = bool(persisted_init.get("gemini_connected") and (saved_gemini_key or secret_gemini_key))

for k, v in [
    ("std_seed_val", _generate_fresh_seed()),
    ("auto_run_counter", 1),
    ("topic_variant_offsets", {}),
    ("active_font_choice", str(persisted_init.get("active_font_choice") or TPT_15_FONTS[0][0])),
    ("active_frame_choice", str(persisted_init.get("active_frame_choice") or list(FRAME_OPTIONS.keys())[0])),
    ("active_print_mode", str(persisted_init.get("active_print_mode") or PRINT_MODE_COLOR)),
    ("ai_cover_png_bytes", None),
    ("ai_cover_msg", ""),
    ("cover_headline_scale", 1.15),
    ("cover_subheadline_scale", 1.1),
    ("dedup_status_msg", ""),
    ("idea_mix_msg", ""),
    ("gemini_pack_msg", ""),
    ("cat_manage_msg", ""),
    ("logo_manage_msg", ""),
    ("gh_manage_msg", ""),
]:
    if k not in st.session_state:
        st.session_state[k] = v

if st.session_state["active_frame_choice"] not in FRAME_OPTIONS:
    st.session_state["active_frame_choice"] = list(FRAME_OPTIONS.keys())[0]
if st.session_state["active_print_mode"] not in PRINT_MODES:
    st.session_state["active_print_mode"] = PRINT_MODE_COLOR

if "gemini_conn_state" not in st.session_state:
    initial_key = saved_gemini_key or secret_gemini_key
    st.session_state["gemini_conn_state"] = {
        "connected": saved_gemini_ok,
        "api_key": initial_key,
        "model": saved_gemini_model,
        "message": f"เชื่อมต่อ {saved_gemini_model} สำเร็จแล้ว" if saved_gemini_ok else "ยังไม่เชื่อมต่อ Gemini API",
    }

from studio_patches import apply_studio_patches
apply_studio_patches()

active_logo_bytes = _load_persistent_logo_bytes()
active_print_mode = st.session_state["active_print_mode"]

st.markdown("## 🐾 Happy Paws Learning — Worksheet Studio")
st.caption('8.5" x 11" US Letter • รองรับโหมดสีและ B&W Print-Friendly • ซิงก์โลโก้/หมวดหมู่ขึ้น GitHub ได้ถาวร')

initial_key_input = st.session_state["gemini_conn_state"]["api_key"] or secret_gemini_key

with st.sidebar:
    st.header("1. เชื่อมต่อ Gemini API")
    user_gemini_key = st.text_input("GEMINI_API_KEY", value=initial_key_input, type="password", key="gemini_key_input")
    active_gemini_key = (user_gemini_key or secret_gemini_key).strip()
    conn_state = st.session_state["gemini_conn_state"]

    if active_gemini_key and (not conn_state["connected"] or conn_state["api_key"] != active_gemini_key):
        ok, mdl, msg = test_and_cache_gemini_connection(active_gemini_key)
        mdl = normalize_gemini_model(mdl)
        st.session_state["gemini_conn_state"] = {"connected": ok, "api_key": active_gemini_key, "model": mdl, "message": msg}
        conn_state = st.session_state["gemini_conn_state"]
        if ok:
            _save_persisted_state({"gemini_api_key": active_gemini_key, "gemini_model": mdl, "gemini_connected": True})

    c_conn1, c_conn2 = st.columns([2, 1])
    with c_conn1:
        st.success(f"✅ {conn_state['model']}") if conn_state["connected"] else st.caption(conn_state["message"])
    with c_conn2:
        if st.button("รีเช็ก", key="recheck_gemini_btn"):
            ok, mdl, msg = test_and_cache_gemini_connection(active_gemini_key)
            mdl = normalize_gemini_model(mdl)
            st.session_state["gemini_conn_state"] = {"connected": ok, "api_key": active_gemini_key, "model": mdl, "message": msg}
            if ok:
                _save_persisted_state({"gemini_api_key": active_gemini_key, "gemini_model": mdl, "gemini_connected": True})
            st.rerun()

    st.divider()
    st.header("2. หมวดหมู่ภาพ & ซิงก์ GitHub")
    persisted_cats_meta = _load_persistent_categories_meta()
    new_cat_name = st.text_input("พิมพ์ชื่อหมวดหมู่ใหม่ก่อน", value="", placeholder="เช่น Animals, Fruits, Dinosaurs", key="new_cat_name_input")
    if st.button("➕ เพิ่มหมวดหมู่และบันทึกถาวร", key="add_cat_btn", use_container_width=True):
        _, msg_cat = _create_persistent_category(new_cat_name)
        st.session_state["cat_manage_msg"] = msg_cat
        if new_cat_name.strip():
            st.session_state["selected_upload_cat"] = new_cat_name.strip()
        st.rerun()
    if st.session_state["cat_manage_msg"]:
        st.caption(st.session_state["cat_manage_msg"])

    cat_names_list = list(persisted_cats_meta.keys())
    if not cat_names_list:
        _create_persistent_category("General Uploaded")
        persisted_cats_meta = _load_persistent_categories_meta()
        cat_names_list = list(persisted_cats_meta.keys())
    if st.session_state.get("selected_upload_cat") not in cat_names_list:
        st.session_state["selected_upload_cat"] = cat_names_list[0]

    target_upload_cat = st.selectbox("เลือกหมวดหมู่ที่ต้องการอัปโหลดรูปเข้า", cat_names_list, key="selected_upload_cat")
    uploaded_imgs = st.file_uploader(
        f"อัปโหลดรูปภาพลงหมวด '{target_upload_cat}'",
        type=["png", "jpg", "jpeg", "webp"],
        accept_multiple_files=True,
        key=f"uploader_for_{target_upload_cat}",
    )
    if uploaded_imgs:
        saved_cnt = _save_files_to_persistent_category(uploaded_imgs, target_upload_cat)
        gh_sync_mgr = _get_github_manager(folder="assets/categories")
        sync_res = sync_category_files_to_github(gh_sync_mgr, target_upload_cat, [(uf.name, uf.getvalue()) for uf in uploaded_imgs])
        sync_note = f" (ซิงก์ GitHub {len(sync_res.get('uploaded', []))} ไฟล์)" if sync_res.get("ok") else ""
        if saved_cnt > 0:
            st.session_state["cat_manage_msg"] = f"บันทึกรูป {saved_cnt} ไฟล์ลงหมวด '{target_upload_cat}' แล้ว{sync_note}"
            st.session_state["std_seed_val"] = _generate_fresh_seed()
            st.session_state["auto_run_counter"] += 1
            st.session_state.pop("std_art_cache_key", None)
            st.rerun()

    if st.button("☁️ ดึงหมวดหมู่จาก GitHub กลับมาแคช", key="pull_gh_cats_btn", use_container_width=True):
        gh_sync_mgr = _get_github_manager(folder="assets/categories")
        manifest_map = load_remote_categories_manifest(gh_sync_mgr)
        pulled_total = 0
        for cname in manifest_map.keys():
            _create_persistent_category(cname)
            pulled_total += download_category_to_local_dir(gh_sync_mgr, cname, PERSISTENT_CAT_ROOT)
        st.session_state["cat_manage_msg"] = f"ดึงรูปจาก GitHub กลับมาแคช {pulled_total} ไฟล์"
        st.session_state.pop("std_art_cache_key", None)
        st.rerun()

    uploaded_fonts = st.file_uploader("อัปโหลดฟอนต์เพิ่มเติม (.ttf)", type=["ttf"], accept_multiple_files=True)
    saved_user_fonts = _save_uploaded_files(uploaded_fonts, "custom_fonts")
    custom_font_path: Path | None = saved_user_fonts[0] if saved_user_fonts else None

    extra_cat_dirs = {cname: Path(dpath) for cname, dpath in persisted_cats_meta.items()}
    categories_map = scan_categorized_images(extra_category_dirs=extra_cat_dirs or None)
    all_cats = list(categories_map.keys())
    selected_categories = st.multiselect("หมวดรูปภาพโจทย์ (ปล่อยว่าง = ใช้ทุกหมวด)", all_cats, default=all_cats)

    st.divider()
    st.header("3. ตั้งค่าชุดใบงาน (US Curriculum)")
    grade_level = st.selectbox("ระดับชั้น (US Grade Level)", list(GRADE_LEVELS.keys()), index=1)
    subject = st.selectbox("วิชา (Subject)", ["Math"], index=0)
    grade_topic_map = get_topics_for_grade(grade_level)

    topic_mode_ui = st.radio(
        "โหมดเลือกหัวข้อ",
        ["ใช้ทุกหัวข้อในระดับชั้น (All 30)", "เลือกผสมหลายหัวข้อ (Mix Topics)", "เลือกหัวข้อเดียว (Single Topic)", "✏️ พิมพ์หัวข้อเอง (Custom Topic)"],
        index=0,
    )
    custom_topic_text = st.text_input("พิมพ์หัวข้อที่ต้องการ (เมื่อเลือก Custom Topic)", value="", key="custom_topic_input_box")

    all_t_keys = list(grade_topic_map.keys())
    if topic_mode_ui == "✏️ พิมพ์หัวข้อเอง (Custom Topic)" and custom_topic_text.strip():
        topic_choice, selected_topics = "CUSTOM_TOPIC", ["CUSTOM_TOPIC"]
    elif topic_mode_ui == "เลือกหัวข้อเดียว (Single Topic)":
        topic_choice = "SINGLE_TOPIC"
        single_t = st.selectbox("เลือกหัวข้อ", all_t_keys, format_func=lambda k: grade_topic_map[k][0])
        selected_topics = [single_t]
    elif topic_mode_ui == "เลือกผสมหลายหัวข้อ (Mix Topics)":
        topic_choice = "MIX_TOPICS"
        selected_topics = st.multiselect("เลือกหัวข้อที่ต้องการผสม", all_t_keys, default=all_t_keys[:6], format_func=lambda k: grade_topic_map[k][0]) or all_t_keys
    else:
        topic_choice, selected_topics = "ALL_IN_GRADE", all_t_keys

    if "frame_dropdown_main" not in st.session_state:
        st.session_state["frame_dropdown_main"] = st.session_state["active_frame_choice"]
    frame_style = st.selectbox("สไตล์กรอบ (Frame Style)", list(FRAME_OPTIONS.keys()), key="frame_dropdown_main")
    if frame_style != st.session_state["active_frame_choice"]:
        st.session_state["active_frame_choice"] = frame_style
        _save_persisted_state({"active_frame_choice": frame_style})
        st.session_state.pop("std_art_cache_key", None)

    print_mode = st.selectbox("🖨️ โหมดการพิมพ์ (Print Mode)", PRINT_MODES, index=PRINT_MODES.index(active_print_mode), key="print_mode_select")
    if print_mode != st.session_state["active_print_mode"]:
        st.session_state["active_print_mode"] = print_mode
        _save_persisted_state({"active_print_mode": print_mode})
        st.session_state["ai_cover_png_bytes"] = None
        st.session_state.pop("std_art_cache_key", None)
        st.rerun()

    difficulty = st.selectbox("ระดับความยาก (Difficulty)", list(DIFFICULTY_PROFILES.keys()), index=1)
    total_pages = st.slider("จำนวนหน้าใบงาน (สูงสุด 100 หน้า)", min_value=1, max_value=100, value=25)

    selection_signature = (grade_level, difficulty, topic_choice, custom_topic_text.strip(), tuple(selected_topics), tuple(selected_categories), int(total_pages))
    if st.session_state.get("last_selection_signature") != selection_signature:
        st.session_state["last_selection_signature"] = selection_signature
        st.session_state["std_seed_val"] = _generate_fresh_seed()
        st.session_state["auto_run_counter"] += 1
        st.session_state["idea_mix_msg"] = ""

    active_cycle_key = _topic_cycle_key(grade_level, topic_choice, custom_topic_text, selected_topics)
    active_variant_offset = _get_variant_offset(active_cycle_key)
    seed = int(st.session_state["std_seed_val"])
    st.caption(f"🎲 Seed: `{seed}` • รอบ: `#{active_variant_offset + 1}`")

    topic_order_mode = st.selectbox("การเรียงลำดับหน้า", ["Varied Every Page", "Grouped by Topic"], index=0)
    include_answer_key = st.checkbox("รวมหน้าเฉลย (Answer Key Overlay)", value=True)


tpt_15_map = _prepare_tpt_15_fonts_cached()
other_fonts_map = discover_available_fonts(extra_font_path=custom_font_path)
combined_font_names = list(dict.fromkeys([lbl for lbl, _ in TPT_15_FONTS] + list(other_fonts_map.keys()) + ["Auto (Default)"]))
current_font_choice = st.session_state["active_font_choice"] if st.session_state["active_font_choice"] in combined_font_names else combined_font_names[0]
effective_font_path = _resolve_font_override(current_font_choice, custom_font_path, tpt_15_map)

cfg = _build_safe_config(
    grade_level=grade_level,
    subject=subject,
    topic_choice=topic_choice,
    custom_topic=custom_topic_text.strip(),
    difficulty=difficulty,
    selected_topics=selected_topics,
    selected_categories=selected_categories,
    total_pages=total_pages,
    seed=int(seed),
    variant_offset=int(active_variant_offset),
    topic_order_mode=topic_order_mode,
    include_answer_key=include_answer_key,
    frame_style=frame_style,
    font_choice=current_font_choice,
    print_mode=active_print_mode,
)

cfg_key = (
    cfg.grade_level, cfg.difficulty, cfg.topic_choice, cfg.custom_topic,
    tuple(cfg.selected_topics), tuple(cfg.selected_categories), cfg.total_pages,
    cfg.seed, int(getattr(cfg, "variant_offset", 0) or 0), cfg.topic_order_mode,
    st.session_state["auto_run_counter"],
)

if "std_pages_data" not in st.session_state or st.session_state.get("std_last_cfg_key") != cfg_key:
    fresh_pages = generate_packet_data(cfg, categories_map)
    fresh_pages, _ = _enforce_strict_dedup(fresh_pages, cfg, categories_map, seed_val=int(seed))
    st.session_state["std_pages_data"] = fresh_pages
    st.session_state["std_last_cfg_key"] = cfg_key
    st.session_state["dedup_status_msg"] = ""
    st.session_state.pop("std_art_cache_key", None)

pages_data = st.session_state["std_pages_data"]
grade_short = GRADE_LEVELS.get(cfg.grade_level, {}).get("grade_tag", cfg.grade_level)

if "cover_plan" not in st.session_state or st.session_state.get("cover_plan_grade") != grade_short:
    st.session_state["cover_plan"] = CoverDesignPlan(
        headline=f"{grade_short.upper()} MATH",
        subheadline=f"US Curriculum • {cfg.difficulty}",
        badge_text="NO PREP PRINTABLE",
        story_caption=f"NO PREP PRINTABLE • {len(pages_data)} PAGES",
        source="Standard Local Design",
    )
    st.session_state["cover_plan_grade"] = grade_short

listing_sig = (
    grade_short, cfg.difficulty, cfg.topic_choice, cfg.custom_topic, cfg.topic_order_mode,
    cfg.frame_style, cfg.font_choice, active_print_mode, cfg.include_answer_key, cfg.seed, len(pages_data),
)
if "listing_plan" not in st.session_state or st.session_state.get("listing_plan_key") != listing_sig:
    analyzed_meta = _analyze_tpt_listing_metadata(cfg, pages_data, None)
    st.session_state["listing_plan"] = ListingDesignPlan(
        title=analyzed_meta["title"], tags=analyzed_meta["tags"], description=analyzed_meta["description"],
        source="Analyzed From Actual Pages",
    )
    st.session_state["tpt_listing_meta"] = analyzed_meta
    st.session_state["listing_plan_key"] = listing_sig

cover_plan: CoverDesignPlan = st.session_state["cover_plan"]
listing_plan: ListingDesignPlan = st.session_state["listing_plan"]


def _run_one_click_dedup():
    pgs = copy.deepcopy(st.session_state["std_pages_data"])
    rng = random.SystemRandom()
    changed = 0
    for round_i in range(8):
        seen_global: set[str] = set()
        round_changes = 0
        for p in pgs:
            seen_in_page: set[str] = set()
            for idx, it in enumerate(getattr(p, "items", [])):
                sig = _item_sig(p.format_kind, it)
                g_sig = f"{p.format_kind}|{sig}"
                if sig in seen_in_page or g_sig in seen_global:
                    mutated, _ = _mutate_item_non_duplicate(p, it, cfg, rng, seen_in_page, seen_global, round_i * 100 + idx + 1)
                    p.items[idx] = mutated
                    round_changes += 1
                    changed += 1
                    sig = _item_sig(p.format_kind, mutated)
                    g_sig = f"{p.format_kind}|{sig}"
                seen_in_page.add(sig)
                seen_global.add(g_sig)
        w_chk, c_chk = _count_duplicate_issues(pgs)
        if (w_chk == 0 and c_chk == 0) or (round_changes == 0 and round_i >= 2):
            break
    pgs = _randomize_images_across_pages(pgs, categories_map, selected_categories, rng.randint(1, 9999999))
    w_after, c_after = _count_duplicate_issues(pgs)
    st.session_state["std_pages_data"] = pgs
    st.session_state.pop("std_art_cache_key", None)
    st.session_state["dedup_status_msg"] = f"แก้ไขโจทย์ซ้ำ {changed} ข้อ — ซ้ำในหน้า {w_after} / ข้ามหน้า {c_after}"


col_a1, col_a2, col_a3, col_a4 = st.columns([1.05, 1.15, 1.05, 1.95])
with col_a1:
    if st.button("🎲 สร้างชุดโจทย์ใหม่ทั้งหมด", use_container_width=True):
        st.session_state["std_seed_val"] = _generate_fresh_seed()
        _advance_variant_offset(active_cycle_key, step=1)
        st.session_state["auto_run_counter"] += 1
        st.session_state.pop("std_art_cache_key", None)
        st.rerun()
with col_a2:
    if st.button("✨ Idea Mix / Surprise Mode", type="primary", use_container_width=True):
        sys_rng = random.SystemRandom()
        grade_keys_now = list(get_topics_for_grade(cfg.grade_level).keys())
        mixed_topics = sys_rng.sample(grade_keys_now, sys_rng.randint(min(2, len(grade_keys_now)), len(grade_keys_now)))
        st.session_state["std_seed_val"] = _generate_fresh_seed()
        st.session_state["auto_run_counter"] += 1
        cfg.topic_choice = "MIX_TOPICS"
        cfg.selected_topics = mixed_topics
        st.session_state["std_pages_data"] = generate_packet_data(cfg, categories_map)
        st.session_state.pop("std_art_cache_key", None)
        st.rerun()
with col_a3:
    if st.button("🖼️ เปลี่ยนภาพโจทย์ทั้งชุด", use_container_width=True):
        st.session_state["std_pages_data"] = [rebind_page_to_categories(p, categories_map, selected_categories, random.SystemRandom().randint(10, 9999999)) for p in pages_data]
        st.session_state.pop("std_art_cache_key", None)
        st.rerun()
with col_a4:
    with st.expander("✏️ แก้ไขหน้าใบงานแบบเรียลไทม์ & Gemini"):
        p_target = st.number_input("เลือกหน้าใบงาน", min_value=1, max_value=max(1, len(pages_data)), value=1, key="rt_page_num")
        current_pg = pages_data[int(p_target) - 1] if pages_data else None
        ai_math_prompt = st.text_input("แนวโจทย์ให้ Gemini คิด", value="", key="ai_free_math_prompt")
        if st.button("✨ ให้ Gemini คิดหัวข้อและโจทย์หน้านี้ใหม่", key="ai_free_math_btn"):
            conn_now = st.session_state.get("gemini_conn_state", {})
            ai_pack = None
            for cand_model in get_model_candidates(conn_now.get("model") or LATEST_GEMINI_MODEL):
                ai_pack = generate_creative_math_pack_with_gemini(cfg.grade_level, cfg.difficulty, conn_now.get("api_key") or active_gemini_key, cand_model, ai_math_prompt, 10)
                if ai_pack:
                    break
            if ai_pack and current_pg:
                updated_list = copy.deepcopy(pages_data)
                target_p = updated_list[int(p_target) - 1]
                target_p.title, target_p.instruction = ai_pack["title"], ai_pack["instruction"]
                target_p.items = [{"idx": i, "src": ("cat", None), "op_sym": pr["op"], "left_n": pr["a"], "right_n": pr["b"], "answer": pr["answer"]} for i, pr in enumerate(ai_pack["problems"], 1)]
                st.session_state["std_pages_data"] = updated_list
                st.session_state.pop("std_art_cache_key", None)
                st.rerun()

for msg_key, icon in [("idea_mix_msg", "✨"), ("gemini_pack_msg", "🤖"), ("dedup_status_msg", "⚡"), ("ai_cover_msg", "🎨"), ("gh_manage_msg", "🐙")]:
    if st.session_state.get(msg_key):
        st.info(f"{icon} {st.session_state[msg_key]}")

audit_summary = _audit_packet_full(pages_data)
qa_report = verify_worksheet_packet(pages_data)
m1, m2, m3, m4 = st.columns(4)
m1.metric("📄 จำนวนหน้าใบงาน", f"{audit_summary['total_pages']} หน้า")
m2.metric("📝 โจทย์ทั้งหมด", f"{audit_summary['total_items']} ข้อ")
m3.metric("✅ โจทย์ไม่ซ้ำ", f"{audit_summary['unique_items']} ข้อ")
m4.metric("🛡️ โจทย์ซ้ำ", f"{audit_summary['total_dups']} ข้อ")

q1, q2 = st.columns([3.0, 1.4])
with q1:
    st.success("✅ Duplicate Audit ผ่าน 100%") if (qa_report.passed and audit_summary["total_dups"] == 0) else st.info(f"🔍 ซ้ำในหน้า {audit_summary['within_page_dups']} / ข้ามหน้า {audit_summary['cross_page_dups']}")
with q2:
    if st.button("⚡ คลิกเดียวแก้โจทย์ซ้ำให้เปลี่ยนจริง", type="primary", use_container_width=True, key="banner_dedup_btn"):
        _run_one_click_dedup()
        st.rerun()

art_cache_key = (
    cfg_key, cfg.frame_style, cfg.font_choice, str(effective_font_path), active_print_mode,
    cfg.include_answer_key, len(pages_data), getattr(cover_plan, "headline", ""),
    getattr(cover_plan, "subheadline", ""), getattr(cover_plan, "badge_text", ""),
    float(st.session_state["cover_headline_scale"]), float(st.session_state["cover_subheadline_scale"]),
    bool(st.session_state.get("ai_cover_png_bytes")), len(active_logo_bytes or b""),
    getattr(listing_plan, "title", ""), getattr(listing_plan, "tags", ""), getattr(listing_plan, "description", ""),
)
if st.session_state.get("std_art_cache_key") != art_cache_key:
    st.session_state["std_artifacts"] = _build_standard_artifacts(
        pages_data=pages_data, cfg=cfg, effective_font_path=effective_font_path,
        include_answer_key=include_answer_key, categories_map=categories_map, seed_val=int(seed),
        cover_plan=cover_plan, listing_plan=listing_plan, ai_cover_bytes=st.session_state.get("ai_cover_png_bytes"),
        headline_scale=float(st.session_state["cover_headline_scale"]),
        subheadline_scale=float(st.session_state["cover_subheadline_scale"]),
        logo_bytes=active_logo_bytes, print_mode=active_print_mode,
    )
    st.session_state["std_art_cache_key"] = art_cache_key

art = st.session_state["std_artifacts"]
full_pdf, preview_pdf, preview_pngs, listing_kit, zip_bytes = art["full_pdf"], art["preview_pdf"], art["preview_pngs"], art["listing_kit"], art["zip_bytes"]
cover_png = _ensure_valid_image_bytes(art.get("cover_png"), font_path=effective_font_path, logo_bytes=active_logo_bytes, print_mode=active_print_mode)

st.subheader(f"📥 ดาวน์โหลดไฟล์ทั้งหมด ({len(pages_data)} หน้าใบงาน • {active_print_mode})")
d1, d2, d3, d4 = st.columns(4)
d1.download_button("📄 ดาวน์โหลด PDF ทั้งชุด", data=full_pdf, file_name=f"math_worksheet_seed_{seed}.pdf", mime="application/pdf", use_container_width=True)
d2.download_button("👀 พรีวิว TpT 4 หน้า (PDF)", data=preview_pdf, file_name=f"tpt_4_page_preview_seed_{seed}.pdf", mime="application/pdf", use_container_width=True)
d3.download_button("🖼️ ดาวน์โหลดปก 1:1 (PNG)", data=cover_png, file_name="cover_1x1_square.png", mime="image/png", use_container_width=True)
d4.download_button("📦 ดาวน์โหลด ZIP แพ็กเกจ TpT", data=zip_bytes, file_name=f"happy_paws_bundle_seed_{seed}.zip", mime="application/zip", use_container_width=True)

with st.expander("📁 จัดการรูปภาพบน GitHub", expanded=False):
    gh_folder = st.text_input("โฟลเดอร์เป้าหมายบน GitHub", value="assets/animals", key="gh_target_folder_input").strip("/")
    gh_mgr = _get_github_manager(folder=gh_folder or "assets/animals")
    if gh_mgr is None:
        st.warning("ยังไม่ได้ตั้งค่า `GITHUB_TOKEN` หรือ `GITHUB_REPO`")
    else:
        gh_active_folder = _gh_folder_path(gh_mgr)
        gh_up_files = st.file_uploader("เลือกไฟล์ภาพ", type=["png", "jpg", "jpeg", "webp"], accept_multiple_files=True, key="gh_panel_uploader")
        if gh_up_files and st.checkbox("ยืนยันอัปโหลดขึ้น GitHub", key="gh_confirm_upload_chk"):
            if st.button("ยืนยันและอัปโหลดขึ้น GitHub", key="gh_confirm_upload_btn"):
                for uf in gh_up_files:
                    res_up = gh_mgr.upload_bytes(_gh_join_path(gh_active_folder, uf.name), uf.getvalue(), commit_message=f"Upload {uf.name}")
                    if not res_up.get("ok"):
                        st.error(res_up.get("error") or "อัปโหลดไม่สำเร็จ")
                st.session_state["gh_manage_msg"] = f"อัปโหลด {len(gh_up_files)} ไฟล์สำเร็จ"
                st.rerun()
        gh_matches = gh_mgr.list_files(gh_active_folder)
        for f_item in gh_matches:
            gc1, gc2 = st.columns([4, 1])
            gc1.write(f"`{f_item['path']}`")
            if gc2.button("ลบภาพนี้", key=f"gh_del_item_{f_item['sha']}"):
                gh_mgr.delete_file(f_item["path"], commit_message=f"Delete {f_item['name']}")
                st.rerun()

section_labels = ["🎨 หน้าสร้างหน้าปก 1:1 & AI", "⚡ พรีวิว 1 ใบ", "📄 พรีวิวทุกหน้า & เฉลย", "🛍️ ชื่อเรื่อง & รายละเอียด TpT"]
selected_section = st.radio("เลือกส่วนทำงาน", section_labels, horizontal=True, label_visibility="collapsed")

if selected_section == section_labels[0]:
    c_left, c_right = st.columns([1.05, 1.35])
    with c_left:
        st.image(cover_png, use_container_width=True)
        logo_upload = st.file_uploader("อัปโหลดโลโก้ร้าน", type=["png", "jpg", "jpeg", "webp"], key="persistent_logo_uploader")
        if logo_upload is not None:
            raw_up_logo = logo_upload.getvalue()
            if _save_persistent_logo_bytes(raw_up_logo):
                sync_logo_to_github(_get_github_manager("assets/brand"), raw_up_logo)
                st.session_state["ai_cover_png_bytes"] = None
                st.session_state.pop("std_art_cache_key", None)
                st.rerun()
        if active_logo_bytes and st.button("🗑️ ลบโลโก้ออก", key="remove_logo_btn", use_container_width=True):
            _clear_persistent_logo()
            delete_logo_from_github(_get_github_manager("assets/brand"))
            st.session_state["ai_cover_png_bytes"] = None
            st.session_state.pop("std_art_cache_key", None)
            st.rerun()
    with c_right:
        h1_edit = st.text_input("หัวข้อใหญ่บนปก", value=cover_plan.headline, key="cov_h1")
        h2_edit = st.text_input("หัวข้อรองบนปก", value=cover_plan.subheadline, key="cov_h2")
        b_edit = st.text_input("ข้อความป้ายเด่นบนปก", value=cover_plan.badge_text, key="cov_badge")
        if st.button("อัปเดตข้อความบนปก", key="cov_save_btn", use_container_width=True):
            cover_plan.headline, cover_plan.subheadline, cover_plan.badge_text = h1_edit.strip() or cover_plan.headline, h2_edit.strip() or cover_plan.subheadline, b_edit.strip() or cover_plan.badge_text
            st.session_state["ai_cover_png_bytes"] = None
            st.session_state.pop("std_art_cache_key", None)
            st.rerun()
        if st.button("🤖 สร้างภาพหน้าปก (โหมดฟรี)", type="primary", use_container_width=True, key="gen_ai_cover_btn"):
            conn_now = st.session_state["gemini_conn_state"]
            gen_b, gen_msg = _generate_real_ai_cover_image(cfg, cover_plan, conn_now.get("api_key") or active_gemini_key, conn_now.get("model") or get_primary_model(), font_path=effective_font_path, logo_bytes=active_logo_bytes, print_mode=active_print_mode)
            st.session_state["ai_cover_png_bytes"] = gen_b
            st.session_state["ai_cover_msg"] = gen_msg
            st.session_state.pop("std_art_cache_key", None)
            st.rerun()

elif selected_section == section_labels[1]:
    safe_pg_num = st.number_input("เลือกหน้า", min_value=1, max_value=max(1, len(pages_data)), value=1, key="quick_1p_num")
    one_pdf = render_pdf_from_pages(pages_data, cfg, custom_font_path=effective_font_path, page_subset=[int(safe_pg_num)], include_answer_key=False)
    one_png_list = _render_pdf_to_png_bytes_list(one_pdf, zoom=1.45, page_indices=[0], print_mode=active_print_mode)
    if one_png_list:
        st.image(one_png_list[0][1], use_container_width=True)

elif selected_section == section_labels[2]:
    total_pdf_pages = len(pages_data) * (2 if include_answer_key else 1)
    rendered_batch = _render_pdf_to_png_bytes_list(full_pdf, zoom=1.15, page_indices=list(range(min(12, total_pdf_pages))), print_mode=active_print_mode)
    view_cols = st.columns(3)
    for col_i, (pdf_pg_num, png_b) in enumerate(rendered_batch):
        lbl = f"ใบงาน หน้า {pdf_pg_num}" if pdf_pg_num <= len(pages_data) else f"เฉลย หน้า {pdf_pg_num - len(pages_data)}"
        view_cols[col_i % 3].image(png_b, caption=lbl, use_container_width=True)

else:
    tpt_meta = st.session_state.get("tpt_listing_meta") or _analyze_tpt_listing_metadata(cfg, pages_data, listing_plan)
    edited_title = st.text_input("TpT Title", value=listing_plan.title, max_chars=100, key="lst_title_in")
    edited_tags = st.text_area("TpT Tags", value=listing_plan.tags, height=80, key="lst_tags_in")
    edited_desc = st.text_area("TpT Description", value=listing_plan.description, height=320, key="lst_desc_in")
    if st.button("บันทึกลงไฟล์ ZIP", type="primary", key="lst_save_btn"):
        listing_plan.title, listing_plan.tags, listing_plan.description = edited_title.strip()[:100], edited_tags.strip(), edited_desc.strip()
        st.session_state["tpt_listing_meta"] = _analyze_tpt_listing_metadata(cfg, pages_data, listing_plan)
        st.session_state.pop("std_art_cache_key", None)
        st.rerun()
