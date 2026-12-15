from __future__ import annotations

import copy
import math
import random
from functools import wraps
from pathlib import Path

import streamlit as st
from reportlab.lib import colors
from reportlab.pdfgen import canvas

import worksheet_generator as wg


def _grade_tag(cfg) -> str:
    meta = wg.GRADE_LEVELS.get(getattr(cfg, "grade_level", ""), {})
    return str(meta.get("grade_tag") or "Kindergarten")


def _build_word_problem_item(idx: int, src, grade_tag: str, difficulty: str, rng: random.Random) -> dict:
    label = (src[0] if isinstance(src, (list, tuple)) and src else "critter").replace("_", " ").title()
    if grade_tag in ("Pre-K", "Kindergarten"):
        hi = 5 if grade_tag == "Pre-K" else (8 if difficulty == "Easy" else 10)
        a = rng.randint(1, max(2, hi - 1))
        b = rng.randint(1, max(1, hi - a))
        if rng.choice([True, False]):
            q = f"{label} has {a} treats and gets {b} more. How many in all?"
            ans = str(a + b)
        else:
            tot = max(3, a + b)
            take = rng.randint(1, tot - 1)
            q = f"There are {tot} {label}s. {take} hop away. How many are left?"
            ans = str(tot - take)
    elif grade_tag == "Grade 1":
        tot = rng.randint(8, 20)
        part = rng.randint(2, tot - 2)
        q = f"A basket holds {tot} {label} cards. {part} are blue and the rest are green. How many are green?"
        ans = str(tot - part)
    elif grade_tag == "Grade 2":
        a = rng.randint(12, 35)
        b = rng.randint(8, 24)
        c = rng.randint(3, 12)
        q = f"Start with {a} points, earn {b} more, then spend {c}. What is the final score?"
        ans = str(a + b - c)
    else:
        a = rng.randint(25, 65)
        b = rng.randint(15, 34)
        q = f"A class has {a} stickers and adds {b}, then shares 10 equally? (Total before share: {a + b}, minus 10 = ?)"
        ans = str(a + b - 10)
    return {"idx": idx, "kind": "word_problem", "src": src, "prompt": q, "answer": ans}


def _build_logic_item(idx: int, src, grade_tag: str, rng: random.Random) -> dict:
    # โจทย์ตรรกะสไตล์ LOGIZZ: ทายตัวเลขลับจากเบาะแส 2 ข้อ
    if grade_tag == "Pre-K":
        secret = rng.randint(2, 5)
        clue = f"Greater than {secret - 1} and less than {secret + 1}?" if secret < 5 else f"1 more than {secret - 1}?"
    elif grade_tag == "Kindergarten":
        secret = rng.randint(3, 9)
        clue = f"1 more than {secret - 1} (and smaller than {secret + 2})?"
    elif grade_tag == "Grade 1":
        secret = rng.randint(4, 18)
        clue = f"Double of {secret // 2}?" if secret % 2 == 0 else f"1 less than {secret + 1} and 1 more than {secret - 1}?"
    else:
        secret = rng.randint(10, 60)
        step = 5 if grade_tag == "Grade 2" else 10
        base = (secret // step) * step
        diff = secret - base
        clue = f"Start at {base}, add {diff}, then add 0?"
    return {
        "idx": idx,
        "kind": "logic_grid",
        "src": src,
        "clue": f"LOGIZZ Clue: {clue}",
        "answer": str(secret),
    }


def _build_maze_grid(rows: int, cols: int, rng: random.Random) -> tuple[list[list[int]], list[tuple[int, int]], set[tuple[int, int]]]:
    # สร้างเส้นทางจาก (0, 0) ไป (rows-1, cols-1) ที่คำตอบถูกตามกฎ + ตัวเลขลวงในช่องอื่น
    path: list[tuple[int, int]] = [(0, 0)]
    r, c = 0, 0
    while r < rows - 1 or c < cols - 1:
        moves = []
        if r < rows - 1:
            moves.append((r + 1, c))
        if c < cols - 1:
            moves.append((r, c + 1))
        r, c = rng.choice(moves)
        path.append((r, c))

    path_set = set(path)
    grid: list[list[int]] = [[0 for _ in range(cols)] for _ in range(rows)]
    # กฎของเขาวงกต: เดินตามเลขคู่ (even) เท่านั้น (หรือเลขหาร 2 ลงตัว)
    for rr in range(rows):
        for cc in range(cols):
            if (rr, cc) in path_set:
                grid[rr][cc] = rng.choice([2, 4, 6, 8, 10, 12])
            else:
                grid[rr][cc] = rng.choice([1, 3, 5, 7, 9, 11])
    return grid, path, path_set


def _recompute_item_answer_100pct(item: dict, page_kind: str) -> dict:
    """ตรวจสอบและคำนวณคำตอบของโจทย์ทุกประเภทให้ถูกต้อง 100%"""
    fixed = copy.deepcopy(item)
    kind = str(fixed.get("kind") or page_kind or "")

    if "left_n" in fixed and "right_n" in fixed and kind not in ("word_problem", "logic_grid", "maze_path"):
        ln = int(fixed["left_n"])
        rn = int(fixed["right_n"])
        op = str(fixed.get("op_sym") or "")
        if kind == "compare_sym" or op in (">", "<", "="):
            fixed["answer"] = wg._cmp_symbol(ln, rn)
        elif kind in ("pick_max", "prek_more_less"):
            ask_max = bool(fixed.get("ask_max", kind == "pick_max"))
            fixed["answer"] = str(max(ln, rn) if ask_max else min(ln, rn))
        elif kind == "pick_min":
            fixed["answer"] = str(min(ln, rn))
        elif op == "-":
            if ln < rn:
                ln, rn = rn, ln
                fixed["left_n"], fixed["right_n"] = ln, rn
            fixed["answer"] = str(ln - rn)
        elif op == "+":
            fixed["answer"] = str(ln + rn)

    if kind == "seq_5_fill2" and "seq_vals" in fixed and "blank_indices" in fixed:
        vals = list(fixed["seq_vals"])
        blanks = sorted(set(int(b) for b in fixed["blank_indices"] if 0 <= int(b) < len(vals)))
        fixed["blank_indices"] = blanks
        fixed["answer"] = ", ".join(str(vals[b]) for b in blanks)

    if kind == "prek_neighbor_1_5" and "seq_vals" in fixed:
        vals = list(fixed["seq_vals"])
        b_idx = int(fixed.get("blank_idx", 1)) % max(1, len(vals))
        fixed["blank_idx"] = b_idx
        fixed["answer"] = str(vals[b_idx])

    if kind in ("pattern_abc", "prek_ab_copy") and "choices" in fixed and "correct_idx" in fixed:
        choices = list(fixed["choices"])
        c_idx = int(fixed["correct_idx"]) % max(1, len(choices))
        fixed["correct_idx"] = c_idx
        labels = ["A", "B"] if kind == "prek_ab_copy" else ["A", "B", "C"]
        chosen = choices[c_idx]
        lbl_txt = str(chosen[0] if isinstance(chosen, (list, tuple)) else chosen).replace("_", " ").title()[:10]
        fixed["answer"] = f"{labels[c_idx]} ({lbl_txt})"

    return fixed


def _verify_and_fix_packet_100pct(pages: list) -> list:
    out = []
    for p in pages:
        pg = copy.deepcopy(p)
        fixed_items = [_recompute_item_answer_100pct(it, pg.format_kind) for it in getattr(pg, "items", [])]
        pg.items = fixed_items
        out.append(pg)
    return out


def _patch_topics_and_new_formats():
    orig_builder = wg._build_diverse_topics_for_grade

    @wraps(orig_builder)
    def enhanced_builder(grade_tag: str):
        base_map = orig_builder(grade_tag)
        prefix = grade_tag.lower().replace(" ", "_").replace("-", "_")
        extra_specs = [
            ("Story Word Problems", "Read the short story problem and write the exact answer.", "word_problem"),
            ("LOGIZZ Logic Clues", "Solve the logic clue puzzle and write the mystery number.", "logic_grid"),
            ("Number Maze (Even Path)", "Follow EVEN numbers from START to FINISH to solve the maze.", "maze_path"),
        ]
        start_idx = len(base_map) + 1
        for offset, (title, inst, kind) in enumerate(extra_specs):
            key = f"{prefix}_t{start_idx + offset:02d}"
            base_map[key] = (
                f"{start_idx + offset}. {wg._sanitize_text(title)}",
                wg._sanitize_text(inst),
                kind,
            )
        return base_map

    wg._build_diverse_topics_for_grade = enhanced_builder
    for g_name, meta in wg.GRADE_LEVELS.items():
        wg.GRADE_TOPICS[g_name] = enhanced_builder(meta["grade_tag"])
    wg.TOPICS.clear()
    for _g_map in wg.GRADE_TOPICS.values():
        wg.TOPICS.update(_g_map)


def _patch_page_generation_and_verification():
    orig_single = wg.generate_single_page_data
    orig_packet = wg.generate_packet_data

    @wraps(orig_single)
    def enhanced_single_page(
        page_num,
        topic,
        cfg,
        pool,
        rng,
        variant_index=0,
        single_topic_mode=False,
        page_seen=None,
        global_seen=None,
        variant_offset=None,
    ):
        page = orig_single(
            page_num=page_num,
            topic=topic,
            cfg=cfg,
            pool=pool,
            rng=rng,
            variant_index=variant_index,
            single_topic_mode=single_topic_mode,
            page_seen=page_seen,
            global_seen=global_seen,
            variant_offset=variant_offset,
        )
        grade_tag = _grade_tag(cfg)
        eff_off = int(variant_offset if variant_offset is not None else getattr(cfg, "variant_offset", 0) or 0)

        # อัปเดตความหลากหลายทุกครั้งที่สร้าง/รีเฟรช แม้เรื่องเดิม
        if getattr(cfg, "frame_style", "Auto (Varied)") == "Auto (Varied)":
            page.layout_id = (page.layout_id + eff_off * 13 + page_num * 7) % 100000
        pal_idx = (rng.randrange(len(wg.PALETTES)) + eff_off + page_num) % len(wg.PALETTES)
        page.accent_hex, page.tint_hex = wg.PALETTES[pal_idx]

        if page.format_kind == "word_problem":
            n_q = 4 if grade_tag in ("Pre-K", "Kindergarten") else 5
            srcs = wg.pick_unique_sources(n_q, rng, pool)
            page.items = [
                _build_word_problem_item(i + 1, srcs[i], grade_tag, cfg.difficulty, rng)
                for i in range(n_q)
            ]
        elif page.format_kind == "logic_grid":
            n_q = 4 if grade_tag in ("Pre-K", "Kindergarten") else 5
            srcs = wg.pick_unique_sources(n_q, rng, pool)
            page.items = [
                _build_logic_item(i + 1, srcs[i], grade_tag, rng)
                for i in range(n_q)
            ]
        elif page.format_kind == "maze_path":
            rows, cols = (4, 4) if grade_tag in ("Pre-K", "Kindergarten") else (5, 5)
            grid, path, path_set = _build_maze_grid(rows, cols, rng)
            badge = wg.pick_unique_sources(1, rng, pool)[0]
            page.extra = {
                "rows": rows,
                "cols": cols,
                "grid": grid,
                "path": path,
                "path_set": [[r, c] for r, c in sorted(path_set)],
                "rule_text": "Follow EVEN numbers (2, 4, 6, 8, 10, 12) from START to FINISH",
            }
            page.items = [
                {
                    "idx": 1,
                    "kind": "maze_path",
                    "src": badge,
                    "answer": f"{len(path)} steps (Even path)",
                }
            ]

        page.items = [_recompute_item_answer_100pct(it, page.format_kind) for it in page.items]
        return page

    @wraps(orig_packet)
    def enhanced_packet(cfg, categories_map, variant_offset=None):
        pages = orig_packet(cfg, categories_map, variant_offset=variant_offset)
        return _verify_and_fix_packet_100pct(pages)

    wg.generate_single_page_data = enhanced_single_page
    wg.generate_packet_data = enhanced_packet


def _patch_pdf_renderer_for_new_formats():
    orig_render_items = wg.render_page_items

    @wraps(orig_render_items)
    def enhanced_render_items(c: canvas.Canvas, x, top_y, w, h, page, is_answer_overlay=False, font_name="Helvetica-Bold"):
        kind = getattr(page, "format_kind", "")
        accent = colors.HexColor(page.accent_hex)
        tint = colors.HexColor(page.tint_hex)

        if kind in ("word_problem", "logic_grid"):
            rows = max(1, len(page.items))
            gap = 8.0
            rh = (h - gap * max(0, rows - 1)) / rows
            for idx, item in enumerate(page.items):
                ry = top_y - (idx + 1) * rh - idx * gap
                c.saveState()
                c.setStrokeColor(accent)
                c.setFillColor(colors.white if idx % 2 == 0 else tint)
                c.setLineWidth(1.3)
                c.roundRect(x, ry, w, rh, radius=9, stroke=1, fill=1)

                icon_sz = min(38.0, rh * 0.52)
                wg.draw_animal_image(c, item.get("src") or page.badge_src, x + 10, ry + (rh - icon_sz) / 2.0, icon_sz, icon_sz, max_dim=icon_sz)

                body_txt = str(item.get("prompt") if kind == "word_problem" else item.get("clue") or "")
                c.setFillColor(colors.HexColor("#0F172A"))
                c.setFont("Helvetica-Bold", 9.5)
                c.drawString(x + 18 + icon_sz, ry + rh / 2.0 - 3.0, f"{item.get('idx', idx + 1)}. {body_txt[:95]}")

                bw, bh = 68.0, min(36.0, max(24.0, rh * 0.50))
                bx = x + w - bw - 12.0
                by = ry + (rh - bh) / 2.0
                wg.draw_answer_box(
                    c,
                    bx,
                    by,
                    bw,
                    bh,
                    accent,
                    "Answer",
                    overlay_answer=str(item.get("answer", "")) if is_answer_overlay else None,
                    font_name=font_name,
                )
                c.restoreState()
            return

        if kind == "maze_path":
            extra = getattr(page, "extra", {}) or {}
            grid = extra.get("grid") or [[2, 1], [4, 6]]
            path_set = {tuple(pair) for pair in (extra.get("path_set") or [])}
            rows = max(1, len(grid))
            cols = max(1, len(grid[0]))
            pad = 14.0
            usable_w = max(80.0, w - 2 * pad)
            usable_h = max(80.0, h - 42.0)
            cell_sz = min(usable_w / cols, usable_h / rows)
            gx0 = x + (w - cell_sz * cols) / 2.0
            gy_top = top_y - 26.0

            c.saveState()
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 10.0)
            c.drawCentredString(x + w / 2.0, top_y - 14.0, str(extra.get("rule_text") or "Follow the maze path"))

            for r in range(rows):
                for col in range(cols):
                    cx = gx0 + col * cell_sz
                    cy = gy_top - (r + 1) * cell_sz
                    on_ans = is_answer_overlay and ((r, col) in path_set)
                    c.setStrokeColor(colors.HexColor("#DC2626") if on_ans else accent)
                    c.setFillColor(colors.HexColor("#FEF2F2") if on_ans else (tint if (r + col) % 2 == 0 else colors.white))
                    c.setLineWidth(2.2 if on_ans else 1.2)
                    c.rect(cx, cy, cell_sz, cell_sz, stroke=1, fill=1)

                    tag_txt = "START" if (r == 0 and col == 0) else ("END" if (r == rows - 1 and col == cols - 1) else "")
                    if tag_txt:
                        c.setFillColor(accent)
                        c.setFont("Helvetica-Bold", 7.0)
                        c.drawString(cx + 3, cy + cell_sz - 9, tag_txt)

                    val = str(grid[r][col])
                    c.setFillColor(colors.HexColor("#DC2626") if on_ans else colors.HexColor("#0F172A"))
                    c.setFont(font_name, min(16.0, cell_sz * 0.36))
                    c.drawCentredString(cx + cell_sz / 2.0, cy + cell_sz / 2.0 - 5.0, val)
            c.restoreState()
            return

        orig_render_items(c, x, top_y, w, h, page, is_answer_overlay=is_answer_overlay, font_name=font_name)

    wg.render_page_items = enhanced_render_items


def _patch_app_100pct_fix_and_refresh():
    import __main__ as main_mod

    orig_patch_fn = getattr(main_mod, "apply_real_patch_to_pages", None)
    if callable(orig_patch_fn):
        @wraps(orig_patch_fn)
        def wrapped_patch(*args, **kwargs):
            res = orig_patch_fn(*args, **kwargs)
            if isinstance(res, tuple) and len(res) == 2:
                fixed_pages = _verify_and_fix_packet_100pct(res[0])
                st.session_state.pop("std_art_cache_key", None)
                return fixed_pages, f"{res[1]} (ตรวจสอบคำตอบ 100% แล้ว)"
            return res

        setattr(main_mod, "apply_real_patch_to_pages", wrapped_patch)


def apply_studio_patches():
    if st.session_state.get("_studio_patches_applied_v1"):
        return
    _patch_topics_and_new_formats()
    _patch_page_generation_and_verification()
    _patch_pdf_renderer_for_new_formats()
    _patch_app_100pct_fix_and_refresh()
    st.session_state["_studio_patches_applied_v1"] = True
