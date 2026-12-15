from __future__ import annotations

import copy
import random
import re
from functools import wraps

import streamlit as st
from reportlab.lib import colors
from reportlab.pdfgen import canvas

import worksheet_generator as wg

_NOUN_PAIRS: list[tuple[str, str]] = [
    ("Puppy", "Puppies"),
    ("Kitten", "Kittens"),
    ("Bear", "Bears"),
    ("Bunny", "Bunnies"),
    ("Fox", "Foxes"),
    ("Owl", "Owls"),
    ("Frog", "Frogs"),
    ("Turtle", "Turtles"),
    ("Duck", "Ducks"),
    ("Panda", "Pandas"),
]


def _grade_tag(cfg) -> str:
    meta = wg.GRADE_LEVELS.get(getattr(cfg, "grade_level", ""), {})
    return str(meta.get("grade_tag") or "Kindergarten")


def _noun_pair_from_src(src, rng: random.Random) -> tuple[str, str]:
    raw = ""
    if isinstance(src, (list, tuple)) and src:
        raw = str(src[0] or "")
    cleaned = re.sub(r"^(capture|img|image|photo|screenshot|untitled|scan)[_\s-]*", "", raw, flags=re.I)
    cleaned = re.sub(r"[_-]+", " ", cleaned).strip()
    if not cleaned or cleaned.lower() == "none" or re.fullmatch(r"[\d\s]+", cleaned) or len(cleaned) > 16:
        return rng.choice(_NOUN_PAIRS)
    sing = cleaned.title()
    if sing.endswith("y") and len(sing) > 2 and sing[-2].lower() not in "aeiou":
        plur = sing[:-1] + "ies"
    elif sing.endswith(("s", "x", "z", "ch", "sh")):
        plur = sing + "es"
    else:
        plur = sing + "s"
    return (sing, plur)


def _fmt_noun(pair: tuple[str, str], count: int) -> str:
    return pair[0] if int(count) == 1 else pair[1]


def _draw_wrapped_lines(c: canvas.Canvas, text: str, x: float, center_y: float, max_w: float, font_name: str, font_size: float, line_h: float = 12.5):
    words = str(text or "").split()
    if not words:
        return
    lines: list[str] = []
    cur = words[0]
    for w_tok in words[1:]:
        cand = f"{cur} {w_tok}"
        if c.stringWidth(cand, font_name, font_size) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = w_tok
    lines.append(cur)
    lines = lines[:3]

    total_h = (len(lines) - 1) * line_h
    start_y = center_y + total_h / 2.0 - font_size * 0.35
    c.setFont(font_name, font_size)
    for idx, ln in enumerate(lines):
        c.drawString(x, start_y - idx * line_h, ln)


def _build_word_problem_item(
    idx: int,
    src,
    grade_tag: str,
    difficulty: str,
    rng: random.Random,
    variant_salt: int = 0,
    used_prompts: set[str] | None = None,
) -> dict:
    npair = _noun_pair_from_src(src, rng)
    for attempt in range(8):
        mode = (idx + variant_salt + attempt + rng.randint(0, 4)) % 4
        if grade_tag == "Pre-K":
            hi = 3 if difficulty == "Easy" else (4 if difficulty == "Medium" else 5)
            a = rng.randint(1, max(1, hi - 1))
            b = 1 if difficulty == "Easy" else rng.randint(1, max(1, hi - a))
            if mode in (0, 2):
                tot = min(hi, a + b)
                a = rng.randint(1, max(1, tot - 1))
                b = tot - a
                prompt = f"{_fmt_noun(npair, a)} has {a} {_fmt_noun(npair, a).lower()} and gets {b} more. How many in all?"
                ans = str(a + b)
            else:
                tot = rng.randint(2, hi)
                take = 1 if difficulty != "Challenge" else rng.randint(1, tot - 1)
                prompt = f"There are {tot} {_fmt_noun(npair, tot).lower()}. {take} hop away. How many are left?"
                ans = str(tot - take)

        elif grade_tag == "Kindergarten":
            hi = 6 if difficulty == "Easy" else (10 if difficulty == "Medium" else 12)
            if mode == 0:
                a = rng.randint(1, max(2, hi - 2))
                b = rng.randint(1, max(1, hi - a))
                prompt = f"{npair[0]} picks {a} apples in the morning and {b} in the afternoon. How many in all?"
                ans = str(a + b)
            elif mode == 1:
                tot = rng.randint(4, hi)
                take = rng.randint(1, tot - 1)
                prompt = f"{npair[0]} has {tot} shells and gives {take} away. How many left?"
                ans = str(tot - take)
            elif mode == 2:
                a = rng.randint(1, max(2, hi - 2))
                b = rng.randint(1, max(1, hi - a))
                prompt = f"One basket has {a} {_fmt_noun(npair, a).lower()} and another has {b}. How many together?"
                ans = str(a + b)
            else:
                target = rng.randint(4, hi)
                have = rng.randint(1, target - 1)
                prompt = f"{npair[0]} sees {have} {_fmt_noun(npair, have).lower()} and spots {target - have} more. Total?"
                ans = str(target)

        elif grade_tag == "Grade 1":
            hi = 10 if difficulty == "Easy" else (18 if difficulty == "Medium" else 20)
            if mode == 0:
                a = rng.randint(2, max(3, hi - 2))
                b = rng.randint(1, hi - a)
                prompt = f"{npair[0]} collects {a} cards and earns {b} more. How many cards now?"
                ans = str(a + b)
            elif mode == 1:
                tot = rng.randint(7, hi)
                part = rng.randint(2, tot - 2)
                prompt = f"There are {tot} {_fmt_noun(npair, tot).lower()}. {part} are sleeping. How many are awake?"
                ans = str(tot - part)
            elif mode == 2:
                target = rng.randint(6, hi)
                have = rng.randint(2, target - 2)
                prompt = f"{npair[0]} needs {target} stars and has {have}. How many more are needed?"
                ans = str(target - have)
            else:
                a = rng.randint(2, max(3, hi - 3))
                b = rng.randint(1, min(5, hi - a))
                c = rng.randint(1, a + b - 1)
                prompt = f"{npair[0]} has {a} coins, gets {b} more, then spends {c}. Coins left?"
                ans = str(a + b - c)

        elif grade_tag == "Grade 2":
            hi = 25 if difficulty == "Easy" else (45 if difficulty == "Medium" else 60)
            a = rng.randint(10, max(12, hi // 2))
            b = rng.randint(5, max(8, hi // 3))
            c = rng.randint(2, max(4, min(15, (a + b) // 2)))
            if mode % 2 == 0:
                prompt = f"{npair[0]} earns {a} points, gets {b} more, then loses {c}. Final score?"
                ans = str(a + b - c)
            else:
                prompt = f"A box holds {a} {_fmt_noun(npair, a).lower()}. {b} are added and {c} are removed. How many now?"
                ans = str(a + b - c)

        else:
            hi = 50 if difficulty == "Easy" else (85 if difficulty == "Medium" else 100)
            a = rng.randint(20, max(25, hi // 2))
            b = rng.randint(12, max(18, hi // 3))
            c = rng.randint(5, max(10, (a + b) // 3))
            if mode % 2 == 0:
                prompt = f"A shop has {a} {_fmt_noun(npair, a).lower()}, gets {b} more, and sells {c}. How many remain?"
                ans = str(a + b - c)
            else:
                prompt = f"Start with {a}, add {b}, then subtract {c}. What number do you get?"
                ans = str(a + b - c)

        clean_p = wg._sanitize_text(prompt)
        if used_prompts is None or clean_p not in used_prompts:
            if used_prompts is not None:
                used_prompts.add(clean_p)
            return {
                "idx": idx,
                "kind": "word_problem",
                "src": src,
                "prompt": clean_p,
                "answer": str(ans),
            }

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
    used_clues: set[str] | None = None,
) -> dict:
    """สร้างเบาะแส LOGIZZ ที่คำตอบมีค่าเดียวชัดเจน 100% และไม่ซ้ำ"""
    if grade_tag == "Pre-K":
        pool_vals = list(range(2, 6))
    elif grade_tag == "Kindergarten":
        pool_vals = list(range(2, 10))
    elif grade_tag == "Grade 1":
        pool_vals = list(range(4, 20))
    elif grade_tag == "Grade 2":
        pool_vals = list(range(12, 50))
    else:
        pool_vals = list(range(20, 96))

    avail = [v for v in pool_vals if not used_secrets or v not in used_secrets] or pool_vals
    for _ in range(10):
        secret = rng.choice(avail)
        if grade_tag in ("Pre-K", "Kindergarten"):
            c_type = (idx + rng.randint(0, 2)) % 3
            if c_type == 0 and secret > min(pool_vals):
                clue_body = f"1 more than {secret - 1}."
            elif c_type == 1 and secret < max(pool_vals):
                clue_body = f"1 less than {secret + 1}."
            else:
                clue_body = f"After {max(1, secret - 1)} and before {secret + 1}."
        elif grade_tag == "Grade 1":
            if secret % 2 == 0 and idx % 2 == 1:
                clue_body = f"Double of {secret // 2}."
            else:
                clue_body = f"Between {secret - 1} and {secret + 1}."
        elif grade_tag == "Grade 2":
            tens_v = secret // 10
            ones_v = secret % 10
            clue_body = f"{tens_v} tens and {ones_v} ones."
        else:
            clue_body = f"{secret - 5} plus 5."

        full_clue = wg._sanitize_text(f"LOGIZZ Clue: {clue_body}")
        if used_clues is None or full_clue not in used_clues:
            if used_secrets is not None:
                used_secrets.add(secret)
            if used_clues is not None:
                used_clues.add(full_clue)
            return {
                "idx": idx,
                "kind": "logic_grid",
                "src": src,
                "clue": full_clue,
                "answer": str(secret),
            }

    return {
        "idx": idx,
        "kind": "logic_grid",
        "src": src,
        "clue": wg._sanitize_text(f"LOGIZZ Clue: 1 more than {max(1, secret - 1)}."),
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


def _build_secret_code_page_data(page, cfg, pool, rng: random.Random, variant_salt: int):
    """รูปแบบแปลกใหม่: ถอดรหัสตัวเลขจากภาพ (Crack the Secret Code)"""
    grade_tag = _grade_tag(cfg)
    max_val = 4 if grade_tag == "Pre-K" else (6 if grade_tag == "Kindergarten" else (9 if grade_tag == "Grade 1" else 12))
    srcs = wg.pick_unique_sources(3, rng, pool)
    sym_vals = rng.sample(range(1, max_val + 1), 3)
    code_key = [
        {"idx": i, "src": srcs[i], "label": _noun_pair_from_src(srcs[i], rng)[0], "val": sym_vals[i]}
        for i in range(3)
    ]

    n_q = 4 if grade_tag in ("Pre-K", "Kindergarten") else 5
    items = []
    for q_i in range(n_q):
        i1 = (q_i + variant_salt) % 3
        i2 = (q_i + variant_salt + 1 + rng.randint(0, 1)) % 3
        if grade_tag == "Pre-K":
            ans_v = code_key[i1]["val"]
            items.append({
                "idx": q_i + 1,
                "kind": "secret_code",
                "mode": "single",
                "i1": i1,
                "i2": i1,
                "src": srcs[i1],
                "answer": str(ans_v),
            })
        else:
            ans_v = code_key[i1]["val"] + code_key[i2]["val"]
            items.append({
                "idx": q_i + 1,
                "kind": "secret_code",
                "mode": "add2",
                "i1": i1,
                "i2": i2,
                "src": srcs[i1],
                "answer": str(ans_v),
            })

    page.extra = {
        "code_key": code_key,
        "rule_text": "Crack the Code: Use the picture values above to find each answer",
    }
    page.items = items


def _recompute_item_answer_100pct(item: dict, page_kind: str, page_extra: dict | None = None) -> dict:
    fixed = copy.deepcopy(item)
    kind = str(fixed.get("kind") or page_kind or "")

    if kind == "secret_code" and page_extra and "code_key" in page_extra:
        ck = page_extra["code_key"]
        i1 = int(fixed.get("i1", 0)) % len(ck)
        i2 = int(fixed.get("i2", 0)) % len(ck)
        if fixed.get("mode") == "single":
            fixed["answer"] = str(ck[i1]["val"])
        else:
            fixed["answer"] = str(ck[i1]["val"] + ck[i2]["val"])
        return fixed

    if "left_n" in fixed and "right_n" in fixed and kind not in ("word_problem", "logic_grid", "maze_path", "secret_code"):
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
        lbl_txt = _noun_pair_from_src(chosen, random.Random(c_idx + 1))[0][:10]
        fixed["answer"] = f"{labels[c_idx]} ({lbl_txt})"

    return fixed


def _verify_and_fix_packet_100pct(pages: list) -> list:
    out = []
    for p in pages:
        pg = copy.deepcopy(p)
        pg.title = wg._sanitize_text(getattr(pg, "title", ""))
        pg.instruction = wg._sanitize_text(getattr(pg, "instruction", ""))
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
            ("LOGIZZ Logic Clues", "Solve each LOGIZZ clue puzzle and write the mystery number.", "logic_grid"),
            ("Number Maze Path", "Follow the maze rule from START to END to find the path.", "maze_path"),
            ("Secret Picture Code", "Match each picture to its number and solve the code.", "secret_code"),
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


def _resolve_topic_spec(topic_key: str, cfg) -> tuple[str, str, str]:
    grade_tag = _grade_tag(cfg)
    custom_txt = str(getattr(cfg, "custom_topic", "") or "").strip()

    if topic_key == "CUSTOM_TOPIC" and custom_txt:
        low_t = custom_txt.lower()
        if any(k in low_t for k in ("code", "secret", "ถอดรหัส")):
            return ("secret_code", custom_txt, "Match each picture to its number and solve the code.")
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


def _populate_custom_format_items(page, cfg, pool, rng, variant_salt: int):
    grade_tag = _grade_tag(cfg)
    if page.format_kind == "word_problem":
        n_q = 4 if grade_tag in ("Pre-K", "Kindergarten") else 5
        srcs = wg.pick_unique_sources(n_q, rng, pool)
        used_prompts: set[str] = set()
        page.items = [
            _build_word_problem_item(
                i + 1, srcs[i], grade_tag, cfg.difficulty, rng, variant_salt=variant_salt + i, used_prompts=used_prompts
            )
            for i in range(n_q)
        ]
    elif page.format_kind == "logic_grid":
        n_q = 4 if grade_tag in ("Pre-K", "Kindergarten") else 5
        srcs = wg.pick_unique_sources(n_q, rng, pool)
        used_secrets: set[int] = set()
        used_clues: set[str] = set()
        page.items = [
            _build_logic_item(
                i + 1, srcs[i], grade_tag, rng, used_secrets=used_secrets, used_clues=used_clues
            )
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
    elif page.format_kind == "secret_code":
        _build_secret_code_page_data(page, cfg, pool, rng, variant_salt=variant_salt)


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
        page.items = [_recompute_item_answer_100pct(it, page.format_kind, getattr(page, "extra", None)) for it in page.items]
        return page

    @wraps(orig_packet)
    def enhanced_packet(cfg, categories_map, variant_offset=None):
        pages = orig_packet(cfg, categories_map, variant_offset=variant_offset)
        grade_map = wg.get_topics_for_grade(getattr(cfg, "grade_level", "Kindergarten (Ages 5-6)"))
        if getattr(cfg, "topic_choice", "") == "CUSTOM_TOPIC" and str(getattr(cfg, "custom_topic", "") or "").strip():
            active_topics = ["CUSTOM_TOPIC"]
        else:
            active_topics = [t for t in (getattr(cfg, "selected_topics", None) or []) if t in grade_map] or list(grade_map.keys())

        if len(active_topics) == 1 and pages:
            only_topic = active_topics[0]
            locked_kind, locked_title, locked_inst = _resolve_topic_spec(only_topic, cfg)
            grade_tag = _grade_tag(cfg)
            eff_off = int(variant_offset if variant_offset is not None else getattr(cfg, "variant_offset", 0) or 0)
            set_badge = f" • Set #{eff_off + 1}" if eff_off > 0 else ""
            pool = wg.get_pool_for_categories(categories_map, getattr(cfg, "selected_categories", None))
            locked_pages = []
            for idx_p, _ in enumerate(pages, start=1):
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
    pg.items = [_recompute_item_answer_100pct(it, pg.format_kind, getattr(pg, "extra", None)) for it in pg.items]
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
            gap = 9.0
            rh = max(46.0, (h - gap * max(0, rows - 1)) / rows)
            for idx, item in enumerate(page.items):
                ry = top_y - (idx + 1) * rh - idx * gap
                c.saveState()
                c.setStrokeColor(accent)
                c.setFillColor(colors.white if idx % 2 == 0 else tint)
                c.setLineWidth(1.4)
                c.roundRect(x, ry, w, rh, radius=10, stroke=1, fill=1)

                icon_sz = min(38.0, rh * 0.56)
                wg.draw_animal_image(c, item.get("src") or page.badge_src, x + 12, ry + (rh - icon_sz) / 2.0, icon_sz, icon_sz, max_dim=icon_sz)

                bw, bh = 72.0, min(38.0, max(26.0, rh * 0.54))
                bx = x + w - bw - 12.0
                by = ry + (rh - bh) / 2.0

                body_txt = str(item.get("prompt") if kind == "word_problem" else item.get("clue") or "")
                c.setFillColor(colors.HexColor("#0F172A"))
                text_x = x + 22 + icon_sz
                avail_text_w = max(80.0, bx - text_x - 14.0)
                _draw_wrapped_lines(
                    c,
                    f"{item.get('idx', idx + 1)}. {body_txt}",
                    text_x,
                    ry + rh / 2.0,
                    avail_text_w,
                    "Helvetica-Bold",
                    9.6,
                    line_h=12.5,
                )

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
            path = [tuple(pt) for pt in (extra.get("path") or [])]
            path_set = {tuple(pair) for pair in (extra.get("path_set") or [])} or set(path)
            rows = max(1, len(grid))
            cols = max(1, len(grid[0]))
            banner_h = 26.0
            usable_w = max(90.0, w - 24.0)
            usable_h = max(90.0, h - banner_h - 14.0)
            cell_sz = min(usable_w / cols, usable_h / rows)
            gx0 = x + (w - cell_sz * cols) / 2.0
            gy_top = top_y - banner_h

            c.saveState()
            c.setFillColor(tint)
            c.setStrokeColor(accent)
            c.setLineWidth(1.2)
            c.roundRect(x + 6, top_y - 22, w - 12, 19, radius=6, stroke=1, fill=1)
            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 9.8)
            c.drawCentredString(x + w / 2.0, top_y - 15.5, str(extra.get("rule_text") or "Follow the maze path"))

            centers: dict[tuple[int, int], tuple[float, float]] = {}
            for r in range(rows):
                for col in range(cols):
                    cx = gx0 + col * cell_sz
                    cy = gy_top - (r + 1) * cell_sz
                    centers[(r, col)] = (cx + cell_sz / 2.0, cy + cell_sz / 2.0)
                    on_ans = is_answer_overlay and ((r, col) in path_set)
                    c.setStrokeColor(colors.HexColor("#DC2626") if on_ans else accent)
                    c.setFillColor(colors.HexColor("#FEE2E2") if on_ans else (colors.white if (r + col) % 2 == 0 else tint))
                    c.setLineWidth(2.2 if on_ans else 1.3)
                    c.roundRect(cx + 1.5, cy + 1.5, cell_sz - 3, cell_sz - 3, radius=6, stroke=1, fill=1)

                    tag_txt = "START" if (r == 0 and col == 0) else ("END" if (r == rows - 1 and col == cols - 1) else "")
                    if tag_txt:
                        c.setFillColor(colors.HexColor("#DC2626") if on_ans else accent)
                        c.setFont("Helvetica-Bold", 7.2)
                        c.drawString(cx + 5, cy + cell_sz - 11, tag_txt)

                    val = str(grid[r][col])
                    c.setFillColor(colors.HexColor("#DC2626") if on_ans else colors.HexColor("#0F172A"))
                    c.setFont(font_name, min(17.0, cell_sz * 0.36))
                    c.drawCentredString(cx + cell_sz / 2.0, cy + cell_sz / 2.0 - 5.5, val)

            if is_answer_overlay and len(path) >= 2:
                c.setStrokeColor(colors.HexColor("#DC2626"))
                c.setLineWidth(2.4)
                for idx_pt in range(len(path) - 1):
                    p1 = centers.get(tuple(path[idx_pt]))
                    p2 = centers.get(tuple(path[idx_pt + 1]))
                    if p1 and p2:
                        c.line(p1[0], p1[1], p2[0], p2[1])

            c.restoreState()
            return

        if kind == "secret_code":
            extra = getattr(page, "extra", {}) or {}
            code_key = extra.get("code_key") or []
            key_h = min(76.0, max(58.0, h * 0.16))
            key_top = top_y

            c.saveState()
            c.setFillColor(tint)
            c.setStrokeColor(accent)
            c.setLineWidth(1.4)
            c.roundRect(x, key_top - key_h, w, key_h, radius=10, stroke=1, fill=1)

            c.setFillColor(accent)
            c.setFont("Helvetica-Bold", 9.2)
            c.drawString(x + 12, key_top - 14, str(extra.get("rule_text") or "Code Key:"))

            n_keys = max(1, len(code_key))
            slot_w = (w - 24.0) / n_keys
            for k_i, k_entry in enumerate(code_key):
                sx = x + 12.0 + k_i * slot_w
                sy = key_top - key_h + 7.0
                im_sz = min(28.0, key_h - 26.0)
                wg.draw_animal_image(c, k_entry.get("src") or page.badge_src, sx + 6, sy + 2, im_sz, im_sz, max_dim=im_sz)
                c.setFillColor(colors.HexColor("#0F172A"))
                c.setFont(font_name, 11.5)
                c.drawString(sx + 12 + im_sz, sy + im_sz / 2.0 - 4.0, f"= {k_entry.get('val')}")

            q_top = key_top - key_h - 10.0
            q_h_total = max(80.0, q_top - (top_y - h))
            rows = max(1, len(page.items))
            gap = 8.0
            rh = max(40.0, (q_h_total - gap * max(0, rows - 1)) / rows)

            for idx, item in enumerate(page.items):
                ry = q_top - (idx + 1) * rh - idx * gap
                c.setStrokeColor(accent)
                c.setFillColor(colors.white if idx % 2 == 0 else tint)
                c.setLineWidth(1.3)
                c.roundRect(x, ry, w, rh, radius=9, stroke=1, fill=1)

                c.setFillColor(colors.HexColor("#0F172A"))
                c.setFont("Helvetica-Bold", 10.5)
                c.drawString(x + 12, ry + rh / 2.0 - 4.0, f"{item.get('idx', idx + 1)}.")

                im_sz = min(30.0, rh - 10.0)
                i1 = int(item.get("i1", 0)) % max(1, len(code_key))
                i2 = int(item.get("i2", 0)) % max(1, len(code_key))
                cur_x = x + 34.0
                wg.draw_animal_image(c, code_key[i1]["src"], cur_x, ry + (rh - im_sz) / 2.0, im_sz, im_sz, max_dim=im_sz)
                cur_x += im_sz + 8.0

                if item.get("mode") != "single":
                    c.setFont(font_name, 13.0)
                    c.drawString(cur_x, ry + rh / 2.0 - 4.5, "+")
                    cur_x += 18.0
                    wg.draw_animal_image(c, code_key[i2]["src"], cur_x, ry + (rh - im_sz) / 2.0, im_sz, im_sz, max_dim=im_sz)
                    cur_x += im_sz + 8.0

                c.setFont(font_name, 13.0)
                c.drawString(cur_x, ry + rh / 2.0 - 4.5, "=")

                bw, bh = 68.0, min(34.0, max(24.0, rh - 10.0))
                wg.draw_answer_box(
                    c,
                    x + w - bw - 12.0,
                    ry + (rh - bh) / 2.0,
                    bw,
                    bh,
                    accent,
                    "Code",
                    overlay_answer=str(item.get("answer", "")) if is_answer_overlay else None,
                    font_name=font_name,
                )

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
    if st.session_state.get("_studio_patches_applied_v5"):
        return
    _patch_topics_and_new_formats()
    _patch_page_generation_and_verification()
    _patch_pdf_renderer_for_new_formats()
    _patch_app_100pct_fix_and_refresh()
    st.session_state["_studio_patches_applied_v5"] = True
