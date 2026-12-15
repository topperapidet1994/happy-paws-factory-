from __future__ import annotations

import copy
import random
import re
from functools import wraps

import streamlit as st
from reportlab.lib import colors
from reportlab.pdfgen import canvas

import worksheet_generator as wg

_FRIENDLY_NOUNS = [
    "Puppy", "Kitten", "Bear", "Bunny", "Fox", "Owl",
    "Frog", "Turtle", "Duck", "Panda", "Koala", "Penguin",
]


def _grade_tag(cfg) -> str:
    meta = wg.GRADE_LEVELS.get(getattr(cfg, "grade_level", ""), {})
    return str(meta.get("grade_tag") or "Kindergarten")


def _friendly_object_label(src, rng: random.Random) -> str:
    raw = ""
    if isinstance(src, (list, tuple)) and src:
        raw = str(src[0] or "")
    cleaned = re.sub(r"^(capture|img|image|photo|screenshot|untitled|scan)[_\s-]*", "", raw, flags=re.I)
    cleaned = re.sub(r"[_-]+", " ", cleaned).strip()
    # ถ้าชื่อเป็นตัวเลขล้วน หรือยาวเหมือน timestamp/รหัสไฟล์ ให้ใช้คำน่ารักแทน
    if not cleaned or re.fullmatch(r"[\d\s]+", cleaned) or len(cleaned) > 18:
        return rng.choice(_FRIENDLY_NOUNS)
    return cleaned.title()


def _resolve_topic_spec(topic_key: str, cfg) -> tuple[str, str, str]:
    """คืน (format_kind, ชื่อหัวข้อสะอาด, คำสั่ง) สำหรับหัวข้อที่เลือก"""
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
    label = _friendly_object_label(src, rng)
    pick_mode = (idx + variant_salt + rng.randint(0, 3)) % 3

    if grade_tag == "Pre-K":
        hi = 3 if difficulty == "Easy" else (4 if difficulty == "Medium" else 5)
        a = rng.randint(1, max(1, hi - 1))
        b = 1 if difficulty == "Easy" else rng.randint(1, max(1, hi - a))
        if pick_mode == 0:
            prompt = f"{label} has {a} stickers and gets {b} more. How many in all?"
            ans = str(a + b)
        elif pick_mode == 1:
            tot = max(2, min(hi, a + b))
            take = 1 if difficulty != "Challenge" else rng.randint(1, tot - 1)
            prompt = f"There are {tot} {label}s. {take} leave. How many stay?"
            ans = str(tot - take)
        else:
            prompt = f"Count {a} {label}s and add {b} more. What is the total?"
            ans = str(a + b)

    elif grade_tag == "Kindergarten":
        hi = 6 if difficulty == "Easy" else (10 if difficulty == "Medium" else 12)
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
        hi = 10 if difficulty == "Easy" else (18 if difficulty == "Medium" else 20)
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
        hi = 25 if difficulty == "Easy" else (45 if difficulty == "Medium" else 60)
        a = rng.randint(10, max(12, hi // 2))
        b = rng.randint(5, max(8, hi // 3))
        c = rng.randint(2, max(4, min(15, (a + b) // 2)))
        prompt = f"{label} scores {a} points, gains {b} more, then loses {c}. Final score?"
        ans = str(a + b - c)

    else:
        hi = 50 if difficulty == "Easy" else (85 if difficulty == "Medium" else 100)
        a = rng.randint(20, max(25, hi // 2))
        b = rng.randint(12, max(18, hi // 3))
        c = rng.randint(5, max(10, (a + b) // 3))
        prompt = f"Start with {a} {label}s, add {b} more, then subtract {c}. What is the result?"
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
    rng: random.Random,
    used_secrets: set[int] | None = None,
) -> dict:
    secrets_pool = list(range(2, 6)) if grade_tag == "Pre-K" else (
        list(range(2, 10)) if grade_tag == "Kindergarten" else (
            list(range(4, 20)) if grade_tag == "Grade 1" else (
                list(range(12, 50)) if grade_tag == "Grade 2" else list(range(20, 96))
            )
        )
    )
    avail = [s for s in secrets_pool if not used_secrets or s not in used_secrets] or secrets_pool
    secret = rng.choice(avail)
    if used_secrets is not None:
        used_secrets.add(secret)

    if grade_tag in ("Pre-K", "Kindergarten"):
        if idx % 2 == 1 and secret < max(secrets_pool):
            clue = f"Comes right after {secret - 1}."
        else:
            clue = f"Greater than {max(1, secret - 2)} and smaller than {secret + 2}."
    elif grade_tag == "Grade 1":
        if secret % 2 == 0 and idx % 2 == 1:
            clue = f"Double of {secret // 2}."
        else:
            clue = f"1 less than {secret + 1} and 2 more than {secret - 2}."
    elif grade_tag == "Grade 2":
        clue = f"{secret // 10} tens and {secret % 10} ones."
    else:
        clue = f"Start at {max(1, secret - 10)}, add 10, then {secret - (max(1, secret - 10) + 10):+d}."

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
        lbl_txt = _friendly_object_label(chosen, random.Random(c_idx + 1))[:10]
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


def _populate_custom_format_items(page, cfg, pool, rng, variant_salt: int):
    grade_tag = _grade_tag(cfg)
    if page.format_kind == "word_problem":
        n_q = 4 if grade_tag in ("Pre-K", "Kindergarten") else 5
        srcs = wg.pick_unique_sources(n_q, rng, pool)
        page.items = [
            _build_word_problem_item(i + 1, srcs[i], grade_tag, cfg.difficulty, rng, variant_salt=variant_salt + i)
            for i in range(n_q)
        ]
    elif page.format_kind == "logic_grid":
        n_q = 4 if grade_tag in ("Pre-K", "Kindergarten") else 5
        srcs = wg.pick_unique_sources(n_q, rng, pool)
        used_secrets: set[int] = set()
        page.items = [
            _build_logic_item(i + 1, srcs[i], grade_tag, rng, used_secrets=used_secrets)
            for i in range(n_q)
        ]
    elif page.format_kind == "maze_path":
        rows, cols = (4, 4) if grade_tag in ("Pre-K", "Kindergarten") else (5, 5)
        grid, path, path_set, rule_text = _build_maze_grid(rows, cols, grade_tag, rng, variant_salt=variant_salt)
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

        if single_topic_mode:
            locked_kind, locked_title, locked_inst = _resolve_topic_spec(topic, cfg)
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

        _populate_custom_format_items(page, cfg, pool, rng, variant_salt=salt)
        page.items = [_recompute_item_answer_100pct(it, page.format_kind) for it in page.items]
        return page

    @wraps(orig_packet)
    def enhanced_packet(cfg, categories_map, variant_offset=None):
        pages = orig_packet(cfg, categories_map, variant_offset=variant_offset)
        grade_map = wg.get_topics_for_grade(getattr(cfg, "grade_level", "Kindergarten (Ages 5-6)"))
        if getattr(cfg, "topic_choice", "") == "CUSTOM_TOPIC" and str(getattr(cfg, "custom_topic", "") or "").strip():
            active_topics = ["CUSTOM_TOPIC"]
        else:
            active_topics = [t for t in (getattr(cfg, "selected_topics", None) or []) if t in grade_map] or list(grade_map.keys())

        # ถ้าเลือกหัวข้อเดียว (1 หัวข้อ) บังคับให้ทุกหน้าเป็นรูปแบบและหัวข้อเดียวกันล้วน ๆ
        if len(active_topics) == 1 and pages:
            only_topic = active_topics[0]
            locked_kind, locked_title, locked_inst = _resolve_topic_spec(only_topic, cfg)
            grade_tag = _grade_tag(cfg)
            eff_off = int(variant_offset if variant_offset is not None else getattr(cfg, "variant_offset", 0) or 0)
            set_badge = f" • Set #{eff_off + 1}" if eff_off > 0 else ""
            pool = wg.get_pool_for_categories(categories_map, getattr(cfg, "selected_categories", None))
            locked_pages = []
            for idx_p, old_p in enumerate(pages, start=1):
                p_rng = random.Random(int(getattr(cfg, "seed", 2026)) + idx_p * 8191 + eff_off * 104729)
                pg = generate_single_page_data_pure_single(
                    orig_single=orig_single,
                    page_num=idx_p,
                    topic=only_topic,
                    locked_kind=locked_kind,
                    locked_title=locked_title,
                    locked_inst=locked_inst,
                    grade_tag=grade_tag,
                    set_badge=set_badge,
                    cfg=cfg,
                    pool=pool,
                    rng=p_rng,
                    eff_off=eff_off,
                )
                locked_pages.append(pg)
            pages = locked_pages

        return _verify_and_fix_packet_100pct(pages)

    wg.generate_single_page_data = enhanced_single_page
    wg.generate_packet_data = enhanced_packet


def generate_single_page_data_pure_single(
    orig_single,
    page_num: int,
    topic: str,
    locked_kind: str,
    locked_title: str,
    locked_inst: str,
    grade_tag: str,
    set_badge: str,
    cfg,
    pool,
    rng: random.Random,
    eff_off: int,
):
    locked_cfg = copy.copy(cfg)
    locked_cfg.topic_choice = "ALL_IN_GRADE"
    locked_cfg.custom_topic = ""
    grade_map = wg.get_topics_for_grade(getattr(cfg, "grade_level", "Kindergarten (Ages 5-6)"))
    matching_key = next(
        (k for k, (_, _, knd) in grade_map.items() if knd == locked_kind),
        next(iter(grade_map.keys())),
    )
    pg = orig_single(
        page_num=page_num,
        topic=matching_key,
        cfg=locked_cfg,
        pool=pool,
        rng=rng,
        variant_index=0,
        single_topic_mode=False,
        page_seen=set(),
        global_seen=set(),
        variant_offset=eff_off,
    )
    pg.topic = topic
    pg.format_kind = locked_kind
    pg.title = wg._sanitize_text(f"{locked_title} ({grade_tag}){set_badge}")
    pg.instruction = wg._sanitize_text(f"{locked_inst}  •  {cfg.difficulty}")
    if getattr(cfg, "frame_style", "Auto (Varied)") == "Auto (Varied)":
        pg.layout_id = (pg.layout_id + eff_off * 17 + page_num * 11) % 100000
    pal_idx = (rng.randrange(len(wg.PALETTES)) + eff_off + page_num) % len(wg.PALETTES)
    pg.accent_hex, pg.tint_hex = wg.PALETTES[pal_idx]
    for it in pg.items:
        it["kind"] = locked_kind
    _populate_custom_format_items(pg, cfg, pool, rng, variant_salt=eff_off * 31 + page_num * 7)
    pg.items = [_recompute_item_answer_100pct(it, pg.format_kind) for it in pg.items]
    return pg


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
    if st.session_state.get("_studio_patches_applied_v4"):
        return
    _patch_topics_and_new_formats()
    _patch_page_generation_and_verification()
    _patch_pdf_renderer_for_new_formats()
    _patch_app_100pct_fix_and_refresh()
    st.session_state["_studio_patches_applied_v4"] = True
