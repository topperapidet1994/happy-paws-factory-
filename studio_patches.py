from __future__ import annotations

import copy
import random
from functools import wraps

import streamlit as st
from reportlab.lib import colors
from reportlab.pdfgen import canvas

import worksheet_generator as wg


def _grade_tag(cfg) -> str:
    meta = wg.GRADE_LEVELS.get(getattr(cfg, "grade_level", ""), {})
    return str(meta.get("grade_tag") or "Kindergarten")


def _grade_bounds(grade_tag: str, difficulty: str) -> tuple[int, int]:
    diff = str(difficulty or "Medium")
    if grade_tag == "Pre-K":
        return (1, 3 if diff == "Easy" else (4 if diff == "Medium" else 5))
    if grade_tag == "Kindergarten":
        return (1, 6 if diff == "Easy" else (10 if diff == "Medium" else 12))
    if grade_tag == "Grade 1":
        return (1, 10 if diff == "Easy" else (18 if diff == "Medium" else 20))
    if grade_tag == "Grade 2":
        return (5, 25 if diff == "Easy" else (45 if diff == "Medium" else 60))
    return (10, 50 if diff == "Easy" else (85 if diff == "Medium" else 100))


def _resolve_single_topic_kind(topic_key: str, cfg) -> tuple[str, str, str]:
    """คืน (format_kind, ชื่อเรื่อง, คำสั่ง) ของหัวข้อที่เลือกโดยไม่ปนหัวข้ออื่น"""
    grade_tag = _grade_tag(cfg)
    custom_txt = str(getattr(cfg, "custom_topic", "") or "").strip()

    if topic_key == "CUSTOM_TOPIC" and custom_txt:
        low_t = custom_txt.lower()
        if any(k in low_t for k in ("maze", "เขาวงกต")):
            return ("maze_path", custom_txt, "Follow the maze rule from START to END.")
        if any(k in low_t for k in ("logic", "logizz", "ตรรกะ")):
            return ("logic_grid", custom_txt, "Solve each LOGIZZ clue puzzle and write the answer.")
        if any(k in low_t for k in ("word", "story", "โจทย์ปัญหา", "เรื่องเล่า")):
            return ("word_problem", custom_txt, "Read each story problem and write the exact answer.")
        if any(k in low_t for k in ("count", "นับ")):
            if grade_tag == "Pre-K":
                return ("prek_spot_count", custom_txt, "Count the pictures and write the number.")
            if grade_tag == "Grade 1":
                return ("g1_tenframe_count", custom_txt, "Count the grouped objects and write the total.")
            return ("count_box", custom_txt, "Count the objects and write the number.")
        if any(k in low_t for k in ("sub", "minus", "ลบ")):
            return ("g3_high_sub" if grade_tag == "Grade 3" else "sub_row", custom_txt, "Subtract carefully and write the answer.")
        return ("g3_multi_add" if grade_tag == "Grade 3" else "add_row", custom_txt, "Solve each problem carefully.")

    grade_map = wg.get_topics_for_grade(getattr(cfg, "grade_level", "Kindergarten (Ages 5-6)"))
    if topic_key in grade_map:
        raw_title, raw_inst, raw_kind = grade_map[topic_key]
        clean_title = raw_title.split(". ", 1)[-1] if ". " in raw_title else raw_title
        return (str(raw_kind), wg._sanitize_text(clean_title), wg._sanitize_text(raw_inst))

    return ("add_row", "Math Practice", "Solve each problem carefully.")


def _build_word_problem_item(
    idx: int,
    src,
    grade_tag: str,
    difficulty: str,
    rng: random.Random,
    variant_salt: int = 0,
) -> dict:
    label = (src[0] if isinstance(src, (list, tuple)) and src else "critter").replace("_", " ").strip().title() or "Critter"
    low, high = _grade_bounds(grade_tag, difficulty)
    pick_mode = (idx + variant_salt + rng.randint(0, 3)) % 3

    if grade_tag == "Pre-K":
        hi = min(5, max(3, high))
        a = rng.randint(1, max(1, hi - 1))
        b = 1 if difficulty == "Easy" else rng.randint(1, max(1, hi - a))
        if pick_mode == 0:
            prompt = f"{label} has {a} stickers and gets {b} more. How many in all?"
            ans = str(a + b)
        elif pick_mode == 1:
            tot = max(2, min(5, a + b))
            take = 1 if difficulty != "Challenge" else rng.randint(1, tot - 1)
            prompt = f"There are {tot} {label}s. {take} leave. How many stay?"
            ans = str(tot - take)
        else:
            prompt = f"Count {a} {label}s and add {b} more. What is the total?"
            ans = str(a + b)

    elif grade_tag == "Kindergarten":
        hi = min(10, max(5, high))
        a = rng.randint(1, max(2, hi - 2))
        b = rng.randint(1, max(1, hi - a))
        if pick_mode == 0:
            prompt = f"{label} finds {a} apples in the morning and {b} in the afternoon. Total?"
            ans = str(a + b)
        elif pick_mode == 1:
            tot = rng.randint(max(4, a + 1), hi)
            take = rng.randint(1, tot - 1)
            prompt = f"{label} has {tot} shells and gives {take} to a friend. How many left?"
            ans = str(tot - take)
        else:
            prompt = f"One group has {a} {label}s and another has {b}. How many together?"
            ans = str(a + b)

    elif grade_tag == "Grade 1":
        hi = min(20, max(10, high))
        if pick_mode == 0:
            a = rng.randint(2, max(3, hi - 2))
            b = rng.randint(1, hi - a)
            prompt = f"{label} collects {a} cards, then wins {b} more. How many cards now?"
            ans = str(a + b)
        elif pick_mode == 1:
            tot = rng.randint(8, hi)
            part = rng.randint(2, tot - 2)
            prompt = f"There are {tot} {label} toys. {part} are red and the rest are blue. How many blue?"
            ans = str(tot - part)
        else:
            target = rng.randint(6, hi)
            known = rng.randint(2, target - 2)
            prompt = f"{label} needs {target} stars and has {known}. How many more are needed?"
            ans = str(target - known)

    elif grade_tag == "Grade 2":
        hi = min(60, max(25, high))
        a = rng.randint(10, max(12, hi // 2))
        b = rng.randint(5, max(8, hi // 3))
        c = rng.randint(2, max(4, min(15, (a + b) // 2)))
        if pick_mode == 0:
            prompt = f"{label} scores {a} points, gains {b} more, then loses {c}. Final score?"
            ans = str(a + b - c)
        elif pick_mode == 1:
            prompt = f"A box has {a} {label} blocks. {b} are added and {c} are put away. Left?"
            ans = str(a + b - c)
        else:
            prompt = f"{label} saves {a} coins, earns {b} coins, then spends {c}. Coins left?"
            ans = str(a + b - c)

    else:
        hi = min(100, max(50, high))
        a = rng.randint(20, max(25, hi // 2))
        b = rng.randint(12, max(18, hi // 3))
        c = rng.randint(5, max(10, (a + b) // 3))
        if pick_mode == 0:
            prompt = f"A library has {a} {label} books, gets {b} new ones, and lends {c}. Total now?"
            ans = str(a + b - c)
        elif pick_mode == 1:
            prompt = f"{label} packs {a} + {b} stickers and gives away {c} stickers. How many remain?"
            ans = str(a + b - c)
        else:
            prompt = f"Start with {a}, add {b}, then subtract {c}. What number do you get?"
            ans = str(a + b - c)

    return {
        "idx": idx,
        "kind": "word_problem",
        "src": src,
        "prompt": wg._sanitize_text(prompt),
        "answer": str(ans),
    }


def _build_logic_item(
    idx: int,
    src,
    grade_tag: str,
    difficulty: str,
    rng: random.Random,
    variant_salt: int = 0,
) -> dict:
    mode = (idx + variant_salt + rng.randint(0, 3)) % 3
    if grade_tag == "Pre-K":
        secret = rng.randint(2, 5)
        if mode == 0 and secret < 5:
            clue = f"Between {secret - 1} and {secret + 1}."
        elif mode == 1 and secret > 1:
            clue = f"1 more than {secret - 1}."
        else:
            clue = f"Count up to {secret}."
    elif grade_tag == "Kindergarten":
        secret = rng.randint(2, 9)
        if mode == 0:
            clue = f"1 more than {secret - 1} and 1 less than {secret + 1}."
        elif mode == 1:
            clue = f"Smaller than {secret + 2} and greater than {max(1, secret - 2)}."
        else:
            clue = f"Comes right after {secret - 1}."
    elif grade_tag == "Grade 1":
        if mode == 0:
            half_v = rng.randint(2, 9)
            secret = half_v * 2
            clue = f"Double of {half_v}."
        elif mode == 1:
            secret = rng.randint(4, 18)
            clue = f"1 less than {secret + 1} and 2 more than {secret - 2}."
        else:
            secret = rng.randint(5, 19)
            clue = f"Sum of {secret - 2} and 2."
    elif grade_tag == "Grade 2":
        secret = rng.randint(12, 48)
        if mode == 0:
            tens_v = secret // 10
            ones_v = secret % 10
            clue = f"{tens_v} tens and {ones_v} ones."
        elif mode == 1:
            clue = f"5 more than {secret - 5} and 3 less than {secret + 3}."
        else:
            clue = f"Start at {max(1, secret - 8)}, add 8."
    else:
        secret = rng.randint(20, 95)
        if mode == 0:
            tens_v = secret // 10
            ones_v = secret % 10
            clue = f"{tens_v} tens + {ones_v} ones, then + 0."
        elif mode == 1:
            clue = f"10 more than {secret - 10} and 4 less than {secret + 4}."
        else:
            clue = f"{secret + 7} minus 7."

    return {
        "idx": idx,
        "kind": "logic_grid",
        "src": src,
        "clue": wg._sanitize_text(f"LOGIZZ Clue: {clue}"),
        "answer": str(secret),
    }


def _build_maze_grid(
    rows: int,
    cols: int,
    grade_tag: str,
    rng: random.Random,
    variant_salt: int = 0,
) -> tuple[list[list[int]], list[tuple[int, int]], set[tuple[int, int]], str]:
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
    rule_kind = (variant_salt + rng.randint(0, 2)) % 3
    if grade_tag == "Pre-K":
        rule_kind = 0

    if rule_kind == 0:
        good_pool = [2, 4, 6, 8] if grade_tag in ("Pre-K", "Kindergarten") else [2, 4, 6, 8, 10, 12, 14]
        bad_pool = [1, 3, 5, 7] if grade_tag in ("Pre-K", "Kindergarten") else [1, 3, 5, 7, 9, 11, 13]
        rule_text = "Maze Rule: Follow EVEN numbers from START to END"
    elif rule_kind == 1:
        good_pool = [1, 3, 5, 7, 9, 11]
        bad_pool = [2, 4, 6, 8, 10, 12]
        rule_text = "Maze Rule: Follow ODD numbers from START to END"
    else:
        threshold = 5 if grade_tag == "Kindergarten" else (10 if grade_tag == "Grade 1" else 20)
        good_pool = [threshold + k for k in (1, 2, 3, 5, 8)]
        bad_pool = [max(1, threshold - k) for k in (1, 2, 3, 4)]
        rule_text = f"Maze Rule: Follow numbers GREATER than {threshold} from START to END"

    grid: list[list[int]] = [[0 for _ in range(cols)] for _ in range(rows)]
    for rr in range(rows):
        for cc in range(cols):
            if (rr, cc) in path_set:
                grid[rr][cc] = rng.choice(good_pool)
            else:
                grid[rr][cc] = rng.choice(bad_pool)
    return grid, path, path_set, rule_text


def _recompute_item_answer_100pct(item: dict, page_kind: str) -> dict:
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
        if len(blanks) < 2 and len(vals) >= 2:
            blanks = [0, len(vals) - 1]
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
        pg.title = wg._sanitize_text(getattr(pg, "title", ""))
        pg.instruction = wg._sanitize_text(getattr(pg, "instruction", ""))
        pg.items = [_recompute_item_answer_100pct(it, pg.format_kind) for it in getattr(pg, "items", [])]
        out.append(pg)
    return out


def _patch_topics_and_new_formats():
    orig_builder = wg._build_diverse_topics_for_grade

    @wraps(orig_builder)
    def enhanced_builder(grade_tag: str):
        base_map = orig_builder(grade_tag)
        prefix = grade_tag.lower().replace(" ", "_").replace("-", "_")
        extra_specs = [
            ("Story Word Problems", "Read each short story problem and write the exact answer.", "word_problem"),
            ("LOGIZZ Logic Clues", "Solve each LOGIZZ clue puzzle and write the mystery number.", "logic_grid"),
            ("Number Maze Path", "Follow the maze rule from START to END to find the path.", "maze_path"),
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
        grade_tag = _grade_tag(cfg)
        eff_off = int(variant_offset if variant_offset is not None else getattr(cfg, "variant_offset", 0) or 0)
        set_badge = f" • Set #{eff_off + 1}" if eff_off > 0 else ""

        # เมื่ออยู่ในโหมดหัวข้อเดียว (single_topic_mode=True) บังคับให้ใช้เฉพาะรูปแบบของหัวข้อนั้นล้วน ๆ ไม่ปนหัวข้ออื่น
        if single_topic_mode:
            locked_kind, locked_title, locked_inst = _resolve_single_topic_kind(topic, cfg)
            locked_cfg = copy.copy(cfg)
            locked_cfg.topic_choice = "ALL_IN_GRADE"
            locked_cfg.custom_topic = ""
            grade_map = wg.get_topics_for_grade(getattr(cfg, "grade_level", "Kindergarten (Ages 5-6)"))
            matching_key = next(
                (k for k, (_, _, knd) in grade_map.items() if knd == locked_kind),
                next(iter(grade_map.keys())),
            )
            page = orig_single(
                page_num=page_num,
                topic=matching_key,
                cfg=locked_cfg,
                pool=pool,
                rng=rng,
                variant_index=0,
                single_topic_mode=False,
                page_seen=page_seen,
                global_seen=global_seen,
                variant_offset=eff_off,
            )
            page.topic = topic
            page.format_kind = locked_kind
            page.title = wg._sanitize_text(f"{locked_title} ({grade_tag}){set_badge}")
            page.instruction = wg._sanitize_text(f"{locked_inst}  •  {cfg.difficulty}")
            for it in page.items:
                it["kind"] = locked_kind
        else:
            page = orig_single(
                page_num=page_num,
                topic=topic,
                cfg=cfg,
                pool=pool,
                rng=rng,
                variant_index=variant_index,
                single_topic_mode=False,
                page_seen=page_seen,
                global_seen=global_seen,
                variant_offset=variant_offset,
            )

        salt = eff_off * 31 + int(variant_index or 0) * 7 + int(page_num or 1)
        if getattr(cfg, "frame_style", "Auto (Varied)") == "Auto (Varied)":
            page.layout_id = (page.layout_id + eff_off * 17 + page_num * 11) % 100000
        pal_idx = (rng.randrange(len(wg.PALETTES)) + eff_off + page_num) % len(wg.PALETTES)
        page.accent_hex, page.tint_hex = wg.PALETTES[pal_idx]

        if page.format_kind == "word_problem":
            n_q = 4 if grade_tag in ("Pre-K", "Kindergarten") else 5
            srcs = wg.pick_unique_sources(n_q, rng, pool)
            page.items = [
                _build_word_problem_item(i + 1, srcs[i], grade_tag, cfg.difficulty, rng, variant_salt=salt + i)
                for i in range(n_q)
            ]
        elif page.format_kind == "logic_grid":
            n_q = 4 if grade_tag in ("Pre-K", "Kindergarten") else 5
            srcs = wg.pick_unique_sources(n_q, rng, pool)
            page.items = [
                _build_logic_item(i + 1, srcs[i], grade_tag, cfg.difficulty, rng, variant_salt=salt + i)
                for i in range(n_q)
            ]
        elif page.format_kind == "maze_path":
            rows, cols = (4, 4) if grade_tag in ("Pre-K", "Kindergarten") else (5, 5)
            grid, path, path_set, rule_text = _build_maze_grid(rows, cols, grade_tag, rng, variant_salt=salt)
            badge = wg.pick_unique_sources(1, rng, pool)[0]
            page.extra = {
                "rows": rows,
                "cols": cols,
                "grid": grid,
                "path": path,
                "path_set": [[r, c] for r, c in sorted(path_set)],
                "rule_text": rule_text,
            }
            page.items = [
                {
                    "idx": 1,
                    "kind": "maze_path",
                    "src": badge,
                    "answer": f"{len(path)} steps",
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
                c.drawString(x + 18 + icon_sz, ry + rh / 2.0 - 3.0, f"{item.get('idx', idx + 1)}. {body_txt[:96]}")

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
    if st.session_state.get("_studio_patches_applied_v3"):
        return
    _patch_topics_and_new_formats()
    _patch_page_generation_and_verification()
    _patch_pdf_renderer_for_new_formats()
    _patch_app_100pct_fix_and_refresh()
    st.session_state["_studio_patches_applied_v3"] = True
