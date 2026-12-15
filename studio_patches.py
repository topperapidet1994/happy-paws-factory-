from __future__ import annotations

import copy
import random
import re
from functools import wraps

import streamlit as st
from reportlab.lib import colors
from reportlab.pdfgen import canvas

import worksheet_generator as wg

_FALLBACK_NAMES = [
    "Puppy", "Kitten", "Bear", "Bunny", "Fox",
    "Owl", "Frog", "Turtle", "Duck", "Panda",
]


def _grade_tag(cfg) -> str:
    meta = wg.GRADE_LEVELS.get(getattr(cfg, "grade_level", ""), {})
    return str(meta.get("grade_tag") or "Kindergarten")


def _safe_ascii_label(txt: str, fallback: str = "") -> str:
    raw = wg._sanitize_text(str(txt or ""))
    clean = "".join(ch if (32 <= ord(ch) < 127) else " " for ch in raw)
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean if clean else fallback


def _clean_src_name(src, rng: random.Random) -> str:
    raw = str(src[0] if isinstance(src, (list, tuple)) and src else "").strip()
    cleaned = re.sub(r"^(capture|img|image|photo|screenshot|untitled|scan)[_\s-]*", "", raw, flags=re.I)
    cleaned = re.sub(r"[_-]+", " ", cleaned).strip()
    cleaned = _safe_ascii_label(cleaned, "")
    if not cleaned or cleaned.lower() == "none" or re.fullmatch(r"[\d\s]+", cleaned) or len(cleaned) > 16:
        return rng.choice(_FALLBACK_NAMES)
    return cleaned.title()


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
    custom_txt = _safe_ascii_label(str(getattr(cfg, "custom_topic", "") or "").strip(), "")

    if topic_key == "CUSTOM_TOPIC" and custom_txt:
        low_t = custom_txt.lower()
        if any(k in low_t for k in ("maze", "เขาวงกต")):
            return ("maze_path", custom_txt, "Follow the maze rule from START to END.")
        if any(k in low_t for k in ("logic", "logizz", "puzzle", "ตรรกะ")):
            return ("logic_grid", custom_txt, "Find the value of each picture using the logic puzzle clues.")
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
        return (
            str(raw_kind),
            _safe_ascii_label(clean_title, "Math Practice"),
            _safe_ascii_label(raw_inst, "Solve each problem carefully."),
        )

    return ("add_row", "Math Practice", "Solve each problem carefully.")


def _build_word_problem_item(
    idx: int,
    src,
    grade_tag: str,
    difficulty: str,
    rng: random.Random,
    variant_salt: int = 0,
) -> dict:
    label = _clean_src_name(src, rng)
    _, high = _grade_bounds(grade_tag, difficulty)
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
        "prompt": _safe_ascii_label(prompt, f"{label} has {a} items and gets {b} more. Total?"),
        "answer": str(ans),
    }


def _build_visual_logizz_page(page, cfg, pool, rng: random.Random, variant_salt: int):
    """สร้างใบงาน LOGIZZ แบบภาพสมการ / ตาราง Grid Puzzle 4x4 / ตาชั่งสมดุลลูกโซ่"""
    grade_tag = _grade_tag(cfg)
    max_val = 4 if grade_tag == "Pre-K" else (6 if grade_tag == "Kindergarten" else (9 if grade_tag == "Grade 1" else 12))
    srcs = wg.pick_unique_sources(3, rng, pool)
    vals = rng.sample(range(1, max_val + 1), 3)
    v0, v1, v2 = vals[0], vals[1], vals[2]
    style_idx = (variant_salt + rng.randint(0, 2)) % 3

    if style_idx == 0:
        eqs = [
            {"slots": [0, 0, 0], "total": v0 * 3},
            {"slots": [0, 1, 1], "total": v0 + v1 * 2},
            {"slots": [1, 2, 2], "total": v1 + v2 * 2},
        ]
        final_ans = v0 + v1 + v2
        page.extra = {
            "logizz_style": "equation",
            "srcs": srcs,
            "vals": vals,
            "equations": eqs,
            "final_answer": final_ans,
        }
        page.items = [
            {"idx": i + 1, "kind": "logic_grid", "src": srcs[i], "answer": str(vals[i])}
            for i in range(3)
        ] + [{"idx": 4, "kind": "logic_grid", "src": srcs[0], "answer": str(final_ans)}]

    elif style_idx == 1:
        pattern = [
            [0, 0, 0, 0],
            [0, 1, 1, 0],
            [1, 2, 2, 1],
            [0, 1, 2, 0],
        ]
        row_order = [0, 1, 2, 3]
        col_order = [0, 1, 2, 3]
        rng.shuffle(row_order)
        rng.shuffle(col_order)
        grid_idx = [[pattern[r][c] for c in col_order] for r in row_order]
        row_sums = [sum(vals[cell] for cell in r_list) for r_list in grid_idx]
        col_sums = [sum(vals[grid_idx[r][c]] for r in range(4)) for c in range(4)]

        page.extra = {
            "logizz_style": "grid_4x4",
            "srcs": srcs,
            "vals": vals,
            "grid_idx": grid_idx,
            "row_sums": row_sums,
            "col_sums": col_sums,
        }
        page.items = [
            {"idx": i + 1, "kind": "logic_grid", "src": srcs[i], "answer": str(vals[i])}
            for i in range(3)
        ]

    else:
        # ตาชั่ง 3 ชั้นแบบเชื่อมโยงลูกโซ่:
        # ชั้น 1: 1 รูปที่ 2 = val2 (กำหนดค่าเริ่มต้นชัดเจน)
        # ชั้น 2: 1 รูปที่ 1 = mult2 * รูปที่ 2 -> val1 = val2 * mult2
        # ชั้น 3: 1 รูปที่ 0 = mult1 * รูปที่ 1 -> val0 = val1 * mult1
        # คำถามรวม: รูปที่ 0 + รูปที่ 1 + รูปที่ 2 = val0 + val1 + val2
        if grade_tag == "Pre-K":
            val2 = rng.randint(1, 2)
            mult2 = 2
            mult1 = 2
        elif grade_tag == "Kindergarten":
            val2 = rng.randint(1, 3)
            mult2 = rng.choice([2, 3])
            mult1 = rng.choice([2, 3])
        else:
            val2 = rng.randint(2, 5)
            mult2 = rng.choice([2, 3])
            mult1 = rng.choice([2, 3])

        val1 = val2 * mult2
        val0 = val1 * mult1
        ans_small = val0 + val1 + val2
        page.extra = {
            "logizz_style": "scale",
            "srcs": srcs,
            "val2": val2,
            "mult2": mult2,
            "val1": val1,
            "mult1": mult1,
            "val0": val0,
            "ans_small": ans_small,
        }
        page.items = [
            {"idx": 1, "kind": "logic_grid", "src": srcs[0], "answer": str(ans_small)}
        ]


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


def _recompute_item_answer_100pct(item: dict, page_kind: str, page_extra: dict | None = None) -> dict:
    fixed = copy.deepcopy(item)
    kind = str(fixed.get("kind") or page_kind or "")

    if kind == "logic_grid" and page_extra:
        style = page_extra.get("logizz_style")
        if style in ("equation", "grid_4x4") and "vals" in page_extra:
            vals = list(page_extra["vals"])
            idx_zero = int(fixed.get("idx", 1)) - 1
            if 0 <= idx_zero < len(vals):
                fixed["answer"] = str(vals[idx_zero])
            elif style == "equation":
                fixed["answer"] = str(sum(vals))
            return fixed
        if style == "scale":
            if "ans_small" in page_extra:
                fixed["answer"] = str(page_extra["ans_small"])
                return fixed
            v2 = int(page_extra.get("val2", 2))
            m2 = int(page_extra.get("mult2", 2))
            m1 = int(page_extra.get("mult1", 2))
            v1 = int(page_extra.get("val1", v2 * m2))
            v0 = int(page_extra.get("val0", v1 * m1))
            fixed["answer"] = str(v0 + v1 + v2)
            return fixed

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
        lbl_txt = _clean_src_name(chosen, random.Random(c_idx + 1))[:10]
        fixed["answer"] = f"{labels[c_idx]} ({lbl_txt})"

    return fixed


def _verify_and_fix_packet_100pct(pages: list) -> list:
    out = []
    for p in pages:
        pg = copy.deepcopy(p)
        pg.title = _safe_ascii_label(getattr(pg, "title", ""), "Math Worksheet")
        pg.instruction = _safe_ascii_label(getattr(pg, "instruction", ""), "Solve each problem carefully.")
        pg_extra = getattr(pg, "extra", None)
        pg.items = [_recompute_item_answer_100pct(it, pg.format_kind, pg_extra) for it in getattr(pg, "items", [])]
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
            ("LOGIZZ Logic Clues", "Use the picture equations, grid sums, or scale clues to find each secret value.", "logic_grid"),
            ("Number Maze Path", "Follow the maze rule from START to END to find the path.", "maze_path"),
        ]
        start_idx = len(base_map) + 1
        for offset, (title, inst, kind) in enumerate(extra_specs):
            key = f"{prefix}_t{start_idx + offset:02d}"
            base_map[key] = (
                f"{start_idx + offset}. {_safe_ascii_label(title)}",
                _safe_ascii_label(inst),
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
        set_badge = f" - Set #{eff_off + 1}" if eff_off > 0 else ""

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
            page.title = _safe_ascii_label(f"{locked_title} ({grade_tag}){set_badge}")
            page.instruction = _safe_ascii_label(f"{locked_inst} - {cfg.difficulty}")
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
            _build_visual_logizz_page(page, cfg, pool, rng, variant_salt=salt)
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

        page.items = [_recompute_item_answer_100pct(it, page.format_kind, getattr(page, "extra", None)) for it in page.items]
        return page

    @wraps(orig_packet)
    def enhanced_packet(cfg, categories_map, variant_offset=None):
        pages = orig_packet(cfg, categories_map, variant_offset=variant_offset)
        return _verify_and_fix_packet_100pct(pages)

    wg.generate_single_page_data = enhanced_single_page
    wg.generate_packet_data = enhanced_packet


def _draw_visual_logizz(
    c: canvas.Canvas,
    x: float,
    top_y: float,
    w: float,
    h: float,
    page,
    is_answer_overlay: bool,
    font_name: str,
):
    accent = colors.HexColor(page.accent_hex)
    tint = colors.HexColor(page.tint_hex)
    extra = getattr(page, "extra", {}) or {}
    style = extra.get("logizz_style", "equation")
    srcs = extra.get("srcs") or [page.badge_src, page.badge_src, page.badge_src]
    safe_font = font_name if font_name in ("Helvetica-Bold", "Helvetica", "Times-Bold", "Courier-Bold") else "Helvetica-Bold"

    c.saveState()
    if style == "equation":
        eqs = extra.get("equations") or []
        vals = extra.get("vals") or [1, 2, 3]
        final_ans = extra.get("final_answer", sum(vals))

        eq_area_h = h * 0.62
        gap = 8.0
        row_h = (eq_area_h - gap * 2) / 3.0
        for idx, eq in enumerate(eqs[:3]):
            ry = top_y - (idx + 1) * row_h - idx * gap
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if idx % 2 == 0 else tint)
            c.setLineWidth(1.5)
            c.roundRect(x, ry, w, row_h, radius=10, stroke=1, fill=1)

            badge_r = 11.0
            bx_c = x + 20.0
            by_c = ry + row_h / 2.0
            c.setFillColor(accent)
            c.circle(bx_c, by_c, badge_r, stroke=0, fill=1)
            c.setFillColor(colors.white)
            c.setFont(safe_font, 10.5)
            c.drawCentredString(bx_c, by_c - 3.5, str(idx + 1))

            slots = eq.get("slots", [0, 0, 0])
            im_sz = min(38.0, row_h - 14.0)
            cur_x = x + 46.0
            step_w = (w - 155.0) / 3.0
            for s_i, sym_idx in enumerate(slots):
                wg.draw_animal_image(
                    c,
                    srcs[sym_idx % len(srcs)],
                    cur_x,
                    ry + (row_h - im_sz) / 2.0,
                    im_sz,
                    im_sz,
                    max_dim=im_sz,
                )
                cur_x += im_sz + 8.0
                if s_i < len(slots) - 1:
                    c.setFillColor(colors.HexColor("#0F172A"))
                    c.setFont(safe_font, 15.0)
                    c.drawString(cur_x, ry + row_h / 2.0 - 5.0, "+")
                    cur_x += max(18.0, step_w - im_sz - 8.0)

            c.setFillColor(colors.HexColor("#0F172A"))
            c.setFont(safe_font, 15.0)
            c.drawString(x + w - 98.0, ry + row_h / 2.0 - 5.0, "=")

            tot_bw, tot_bh = 56.0, min(38.0, row_h - 12.0)
            c.setStrokeColor(accent)
            c.setFillColor(colors.white)
            c.setLineWidth(1.6)
            c.roundRect(x + w - tot_bw - 14.0, ry + (row_h - tot_bh) / 2.0, tot_bw, tot_bh, radius=7, stroke=1, fill=1)
            c.setFillColor(colors.HexColor("#0F172A"))
            c.setFont(safe_font, 14.0)
            c.drawCentredString(x + w - tot_bw / 2.0 - 14.0, ry + row_h / 2.0 - 5.0, str(eq.get("total", "")))

        bot_top = top_y - eq_area_h - 10.0
        bot_h = max(68.0, bot_top - (top_y - h))
        c.setFillColor(accent)
        c.setFont(safe_font, 11.0)
        c.drawString(x + 6.0, bot_top - 11.0, "Find each value & Final Sum:")

        card_top = bot_top - 18.0
        card_h = max(46.0, bot_h - 22.0)
        slot_w = (w - 18.0) / 4.0
        im_bot = min(30.0, card_h - 10.0)
        for k_i in range(3):
            sx = x + k_i * (slot_w + 6.0)
            c.setStrokeColor(accent)
            c.setFillColor(colors.white)
            c.setLineWidth(1.4)
            c.roundRect(sx, card_top - card_h, slot_w, card_h, radius=8, stroke=1, fill=1)
            wg.draw_animal_image(
                c,
                srcs[k_i],
                sx + 6.0,
                card_top - card_h + (card_h - im_bot) / 2.0,
                im_bot,
                im_bot,
                max_dim=im_bot,
            )

            ans_w = max(30.0, slot_w - im_bot - 16.0)
            ans_h = min(28.0, max(20.0, card_h - 18.0))
            wg.draw_answer_box(
                c,
                sx + slot_w - ans_w - 6.0,
                card_top - card_h + 6.0,
                ans_w,
                ans_h,
                accent,
                "?",
                overlay_answer=str(vals[k_i]) if is_answer_overlay else None,
                font_name=safe_font,
            )

        fx = x + 3 * (slot_w + 6.0)
        c.setStrokeColor(accent)
        c.setFillColor(tint)
        c.setLineWidth(1.6)
        c.roundRect(fx, card_top - card_h, slot_w, card_h, radius=8, stroke=1, fill=1)
        c.setFillColor(accent)
        c.setFont(safe_font, 8.5)
        c.drawCentredString(fx + slot_w / 2.0, card_top - 12.0, "Final Answer")
        ans_sum_h = min(28.0, max(20.0, card_h - 24.0))
        wg.draw_answer_box(
            c,
            fx + 8.0,
            card_top - card_h + 6.0,
            max(28.0, slot_w - 16.0),
            ans_sum_h,
            accent,
            "",
            overlay_answer=str(final_ans) if is_answer_overlay else None,
            font_name=safe_font,
        )

    elif style == "grid_4x4":
        grid_idx = extra.get("grid_idx") or [[0] * 4] * 4
        row_sums = extra.get("row_sums") or [0, 0, 0, 0]
        col_sums = extra.get("col_sums") or [0, 0, 0, 0]
        vals = extra.get("vals") or [1, 2, 3]

        key_h = 56.0
        usable_h = max(140.0, h - key_h - 14.0)
        cell_sz = min((w - 70.0) / 6.0, usable_h / 6.0)
        total_grid_w = cell_sz * 6.0
        gx0 = x + (w - total_grid_w) / 2.0
        gy_top = top_y - 4.0

        col_labels = ["A", "B", "C", "D"]
        for c_i, lbl in enumerate(col_labels):
            cx = gx0 + (c_i + 1) * cell_sz
            cy = gy_top - cell_sz
            c.setStrokeColor(accent)
            c.setFillColor(tint)
            c.rect(cx, cy, cell_sz, cell_sz, stroke=1, fill=1)
            c.setFillColor(accent)
            c.setFont(safe_font, 13.0)
            c.drawCentredString(cx + cell_sz / 2.0, cy + cell_sz / 2.0 - 4.5, lbl)

        for r_i in range(4):
            rx0 = gx0
            ry0 = gy_top - (r_i + 2) * cell_sz
            c.setStrokeColor(accent)
            c.setFillColor(tint)
            c.rect(rx0, ry0, cell_sz, cell_sz, stroke=1, fill=1)
            c.setFillColor(accent)
            c.setFont(safe_font, 13.0)
            c.drawCentredString(rx0 + cell_sz / 2.0, ry0 + cell_sz / 2.0 - 4.5, str(r_i + 1))

            for c_i in range(4):
                cx = gx0 + (c_i + 1) * cell_sz
                c.setStrokeColor(accent)
                c.setFillColor(colors.white)
                c.rect(cx, ry0, cell_sz, cell_sz, stroke=1, fill=1)
                im_s = cell_sz * 0.66
                sym_i = grid_idx[r_i][c_i] % len(srcs)
                wg.draw_animal_image(
                    c,
                    srcs[sym_i],
                    cx + (cell_sz - im_s) / 2.0,
                    ry0 + (cell_sz - im_s) / 2.0,
                    im_s,
                    im_s,
                    max_dim=im_s,
                )

            sx = gx0 + 5 * cell_sz
            c.setStrokeColor(accent)
            c.setFillColor(colors.HexColor("#0F172A"))
            c.roundRect(sx + 4, ry0 + 4, cell_sz - 8, cell_sz - 8, radius=6, stroke=1, fill=1)
            c.setFillColor(colors.white)
            c.setFont(safe_font, 12.0)
            c.drawCentredString(sx + cell_sz / 2.0, ry0 + cell_sz / 2.0 - 4.5, str(row_sums[r_i]))

        by_sum = gy_top - 6 * cell_sz
        for c_i in range(4):
            cx = gx0 + (c_i + 1) * cell_sz
            c.setFillColor(colors.HexColor("#0F172A"))
            c.roundRect(cx + 4, by_sum + 4, cell_sz - 8, cell_sz - 8, radius=6, stroke=1, fill=1)
            c.setFillColor(colors.white)
            c.setFont(safe_font, 12.0)
            c.drawCentredString(cx + cell_sz / 2.0, by_sum + cell_sz / 2.0 - 4.5, str(col_sums[c_i]))

        k_top = by_sum - 10.0
        slot_w = (w - 12.0) / 3.0
        im_k = 28.0
        for k_i in range(3):
            kx = x + k_i * (slot_w + 6.0)
            c.setStrokeColor(accent)
            c.setFillColor(tint)
            c.roundRect(kx, k_top - key_h, slot_w, key_h, radius=8, stroke=1, fill=1)
            wg.draw_animal_image(c, srcs[k_i], kx + 8.0, k_top - key_h + (key_h - im_k) / 2.0, im_k, im_k, max_dim=im_k)
            c.setFillColor(colors.HexColor("#0F172A"))
            c.setFont(safe_font, 13.0)
            c.drawString(kx + 12.0 + im_k, k_top - key_h / 2.0 - 4.5, "=")
            bw = max(32.0, slot_w - im_k - 34.0)
            wg.draw_answer_box(
                c,
                kx + slot_w - bw - 8.0,
                k_top - key_h + (key_h - 30.0) / 2.0,
                bw,
                30.0,
                accent,
                "?",
                overlay_answer=str(vals[k_i]) if is_answer_overlay else None,
                font_name=safe_font,
            )

    else:
        # ตาชั่ง 3 ชั้นเชื่อมโยงแบบลูกโซ่ ใช้ค่าจาก extra ของหน้านั้นๆ เท่านั้น
        val2 = int(extra.get("val2", 2))
        mult2 = int(extra.get("mult2", 2))
        val1 = int(extra.get("val1", val2 * mult2))
        mult1 = int(extra.get("mult1", 2))
        val0 = int(extra.get("val0", val1 * mult1))
        total_sum = int(extra.get("ans_small", val0 + val1 + val2))

        gap = 10.0
        row_h = (h - gap * 2) / 3.0
        im_s = min(30.0, row_h * 0.36)

        for t_i in range(3):
            ry = top_y - (t_i + 1) * row_h - t_i * gap
            c.setStrokeColor(accent)
            c.setFillColor(colors.white if t_i % 2 == 0 else tint)
            c.setLineWidth(1.4)
            c.roundRect(x, ry, w, row_h, radius=10, stroke=1, fill=1)

            mid_x = x + w * 0.48
            beam_y = ry + row_h * 0.42
            p = c.beginPath()
            p.moveTo(mid_x, beam_y)
            p.lineTo(mid_x - 13.0, ry + 10.0)
            p.lineTo(mid_x + 13.0, ry + 10.0)
            p.close()
            c.setFillColor(accent)
            c.drawPath(p, stroke=0, fill=1)

            c.setStrokeColor(colors.HexColor("#0F172A"))
            c.setLineWidth(2.4)
            c.line(x + 24.0, beam_y, x + w - 24.0, beam_y)

            if t_i == 0:
                # 1 รูปที่ 2 = val2
                wg.draw_animal_image(c, srcs[2], x + 36.0, beam_y + 4.0, im_s, im_s, max_dim=im_s)
                c.setFillColor(colors.HexColor("#0F172A"))
                c.setFont(safe_font, 13.0)
                c.drawCentredString(mid_x, beam_y + 10.0, "=")
                c.setFillColor(accent)
                c.setFont(safe_font, 13.5)
                c.drawString(mid_x + 24.0, beam_y + 10.0, f"Value = {val2}")
            elif t_i == 1:
                # 1 รูปที่ 1 = mult2 * รูปที่ 2
                wg.draw_animal_image(c, srcs[1], x + 36.0, beam_y + 4.0, im_s, im_s, max_dim=im_s)
                c.setFillColor(colors.HexColor("#0F172A"))
                c.setFont(safe_font, 13.0)
                c.drawCentredString(mid_x, beam_y + 10.0, "=")
                rx = mid_x + 24.0
                for _ in range(mult2):
                    wg.draw_animal_image(c, srcs[2], rx, beam_y + 4.0, im_s, im_s, max_dim=im_s)
                    rx += im_s + 5.0
                if is_answer_overlay:
                    c.setFillColor(accent)
                    c.setFont(safe_font, 11.5)
                    c.drawRightString(x + w - 28.0, beam_y + 10.0, f"(= {val1})")
            else:
                # 1 รูปที่ 0 = mult1 * รูปที่ 1 -> รวมทั้ง 3 รูป (รูป0 + รูป1 + รูป2) = total_sum
                wg.draw_animal_image(c, srcs[0], x + 36.0, beam_y + 4.0, im_s, im_s, max_dim=im_s)
                c.setFillColor(colors.HexColor("#0F172A"))
                c.setFont(safe_font, 13.0)
                c.drawCentredString(mid_x, beam_y + 10.0, "=")
                rx = mid_x + 24.0
                for _ in range(mult1):
                    wg.draw_animal_image(c, srcs[1], rx, beam_y + 4.0, im_s, im_s, max_dim=im_s)
                    rx += im_s + 5.0
                if is_answer_overlay:
                    c.setFillColor(accent)
                    c.setFont(safe_font, 11.5)
                    c.drawRightString(x + w - 28.0, beam_y + 10.0, f"(= {val0})")

        # แถบสรุปผลรวมทั้ง 3 รูปด้านล่างสุด
        sum_h = 34.0
        sy = top_y - h
        c.setStrokeColor(accent)
        c.setFillColor(tint)
        c.setLineWidth(1.4)
        c.roundRect(x, sy, w, sum_h, radius=8, stroke=1, fill=1)

        cur_x = x + 14.0
        for s_i in range(3):
            wg.draw_animal_image(c, srcs[s_i], cur_x, sy + (sum_h - 22.0) / 2.0, 22.0, 22.0, max_dim=22.0)
            cur_x += 26.0
            if s_i < 2:
                c.setFillColor(colors.HexColor("#0F172A"))
                c.setFont(safe_font, 12.0)
                c.drawString(cur_x, sy + 12.0, "+")
                cur_x += 14.0

        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont(safe_font, 13.0)
        c.drawString(cur_x + 4.0, sy + 12.0, "=")

        wg.draw_answer_box(
            c,
            cur_x + 24.0,
            sy + 4.0,
            76.0,
            26.0,
            accent,
            "All 3 Sum",
            overlay_answer=str(total_sum) if is_answer_overlay else None,
            font_name=safe_font,
        )
        if is_answer_overlay:
            c.setFillColor(accent)
            c.setFont(safe_font, 10.5)
            c.drawRightString(x + w - 14.0, sy + 12.0, f"{val0}+{val1}+{val2}={total_sum}")

    c.restoreState()


def _patch_pdf_renderer_for_new_formats():
    orig_render_items = wg.render_page_items

    @wraps(orig_render_items)
    def enhanced_render_items(c: canvas.Canvas, x, top_y, w, h, page, is_answer_overlay=False, font_name="Helvetica-Bold"):
        kind = getattr(page, "format_kind", "")
        accent = colors.HexColor(page.accent_hex)
        tint = colors.HexColor(page.tint_hex)
        safe_font = font_name if font_name in ("Helvetica-Bold", "Helvetica", "Times-Bold", "Courier-Bold") else "Helvetica-Bold"

        if kind == "logic_grid" and (getattr(page, "extra", {}) or {}).get("logizz_style"):
            _draw_visual_logizz(c, x, top_y, w, h, page, is_answer_overlay=is_answer_overlay, font_name=safe_font)
            return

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

                body_txt = _safe_ascii_label(
                    str(item.get("prompt") if kind == "word_problem" else item.get("clue") or ""),
                    "Solve the problem.",
                )
                c.setFillColor(colors.HexColor("#0F172A"))
                c.setFont(safe_font, 9.5)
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
                    font_name=safe_font,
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
            c.setFont(safe_font, 10.0)
            c.drawCentredString(
                x + w / 2.0,
                top_y - 14.0,
                _safe_ascii_label(str(extra.get("rule_text") or "Follow the maze path"), "Follow the maze path"),
            )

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
                    c.setFont(safe_font, min(16.0, cell_sz * 0.36))
                    c.drawCentredString(cx + cell_sz / 2.0, cy + cell_sz / 2.0 - 5.0, val)
            c.restoreState()
            return

        orig_render_items(c, x, top_y, w, h, page, is_answer_overlay=is_answer_overlay, font_name=safe_font)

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
    if st.session_state.get("_studio_patches_applied_v8"):
        return
    _patch_topics_and_new_formats()
    _patch_page_generation_and_verification()
    _patch_pdf_renderer_for_new_formats()
    _patch_app_100pct_fix_and_refresh()
    st.session_state["_studio_patches_applied_v8"] = True
