from __future__ import annotations

import copy
import random
import re
import textwrap
from collections import Counter
from functools import wraps
from pathlib import Path
from typing import Any

import streamlit as st
from reportlab.lib import colors
from reportlab.pdfgen import canvas

import worksheet_generator as wg

_FALLBACK_NAMES = [
    "Puppy", "Kitten", "Bear", "Bunny", "Fox",
    "Owl", "Frog", "Turtle", "Duck", "Panda",
]

_IRREGULAR_PLURALS = {
    "sloth": "sloths",
    "rhinoceros": "rhinoceroses",
    "hippopotamus": "hippopotamuses",
    "octopus": "octopuses",
    "deer": "deer",
    "sheep": "sheep",
    "fish": "fish",
    "goose": "geese",
    "mouse": "mice",
    "ox": "oxen",
}

TPT_MATH_SUBJECT_AREAS: dict[str, dict[str, Any]] = {
    "Basic Operations": {
        "keywords": ["together", "add", "plus", "gives", "left", "subtract", "minus", "multiply", "divide"],
        "default_reason": "มีโจทย์การรวมกลุ่ม (บวก) และการหักออก/แจกออก (ลบ) พื้นฐาน",
    },
    "Numbers": {
        "keywords": ["how many", "count", "group", "shells", "one group", "another has", "even", "odd", "greater"],
        "default_reason": "เน้นการนับจำนวน การเปรียบเทียบจำนวน และการจัดการจำนวน",
    },
    "Arithmetic": {
        "keywords": ["together", "left", "how many", "total"],
        "default_reason": "เป็นเลขคณิตพื้นฐานสำหรับฝึกคำนวณและตีความโจทย์",
    },
    "Mental Math": {
        "keywords": ["how many", "left", "together"],
        "default_reason": "เหมาะสำหรับฝึกคิดเลขและนึกภาพตามจำนวน",
    },
    "Math Test Prep": {
        "keywords": ["exact answer", "read each", "problem"],
        "default_reason": "ฝึกอ่านจับใจความและหาคำตอบที่ถูกต้องแบบโจทย์ฝึกทักษะ",
    },
    "Other (Math)": {
        "keywords": ["maze", "logic", "clue", "puzzle"],
        "default_reason": "มีโจทย์แนวตรรกะ/เขาวงกต/ปริศนาตัวเลขที่ช่วยต่อยอดการคิดวิเคราะห์",
    },
    "Measurement": {"keywords": ["inch", "cm", "meter", "gram", "liter", "long", "heavy", "time"], "default_reason": "เกี่ยวกับการวัด"},
    "Money Math": {"keywords": ["dollar", "cent", "coin", "buy", "cost", "price", "change"], "default_reason": "เกี่ยวกับเงินและการซื้อขาย"},
    "Geometry": {"keywords": ["shape", "circle", "square", "triangle", "angle", "area", "perimeter"], "default_reason": "เกี่ยวกับรูปทรงและเรขาคณิต"},
    "Graphing": {"keywords": ["graph", "chart", "bar", "plot", "tally"], "default_reason": "เกี่ยวกับกราฟและแผนภูมิ"},
    "Place Value": {"keywords": ["tens", "ones", "hundreds", "place value", "digit"], "default_reason": "เกี่ยวกับค่าประจำหลัก"},
    "Fractions": {"keywords": ["half", "quarter", "fraction", "third", "out of"], "default_reason": "เกี่ยวกับเศษส่วน"},
    "Decimals": {"keywords": ["decimal", "point", "."], "default_reason": "เกี่ยวกับทศนิยม"},
}


def _grade_tag(cfg) -> str:
    meta = wg.GRADE_LEVELS.get(getattr(cfg, "grade_level", ""), {})
    return str(meta.get("grade_tag") or "Kindergarten")


def _safe_ascii_label(txt: str, fallback: str = "") -> str:
    raw = wg._sanitize_text(str(txt or ""))
    clean = "".join(ch if (32 <= ord(ch) < 127) else " " for ch in raw)
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean if clean else fallback


def _clean_src_name(src, rng: random.Random) -> str:
    cand_raw = ""
    if isinstance(src, (list, tuple)):
        if len(src) >= 1 and str(src[0] or "").strip():
            cand_raw = str(src[0]).strip()
        if (not cand_raw or cand_raw.lower() in {"cat", "none", "animal", "animals"}) and len(src) >= 2 and src[1]:
            cand_raw = Path(str(src[1])).stem

    cleaned = re.sub(r"^(capture|img|image|photo|screenshot|untitled|scan)[_\s-]*", "", cand_raw, flags=re.I)
    cleaned = re.sub(r"[_\s-]*\d+$", "", cleaned)
    cleaned = re.sub(r"[_-]+", " ", cleaned).strip()
    cleaned = _safe_ascii_label(cleaned, "")
    if not cleaned or cleaned.lower() in {"none", "cat", "animal", "animals"} or re.fullmatch(r"[\d\s]+", cleaned):
        return rng.choice(_FALLBACK_NAMES)
    return " ".join(w.capitalize() for w in cleaned.split())


def _pluralize_noun(word: str, count: int) -> str:
    w = str(word or "item").strip()
    low = w.lower()
    if count == 1:
        return _IRREGULAR_PLURALS.get(low, w) if low in ("deer", "sheep", "fish") else w
    if low in _IRREGULAR_PLURALS:
        pl = _IRREGULAR_PLURALS[low]
        return pl.capitalize() if w[:1].isupper() else pl
    if low.endswith("y") and len(w) > 1 and low[-2] not in "aeiou":
        return f"{w[:-1]}ies"
    if low.endswith(("s", "x", "z", "ch", "sh")):
        return f"{w}es"
    return f"{w}s"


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


def analyze_pages_for_tpt(pages: list, max_select: int = 3) -> dict[str, Any]:
    add_count = sub_count = visual_count = total_items = 0
    numbers_seen: list[int] = []
    kinds_seen: Counter[str] = Counter()
    texts: list[str] = []

    for pg in pages or []:
        kind = str(getattr(pg, "format_kind", "") or "unknown")
        kinds_seen[kind] += 1
        title = str(getattr(pg, "title", "") or "")
        inst = str(getattr(pg, "instruction", "") or "")
        texts.append(f"{title} {inst}".lower())

        extra = getattr(pg, "extra", None)
        if isinstance(extra, dict):
            if "grid" in extra:
                for row in extra["grid"]:
                    for cell in row:
                        if isinstance(cell, int):
                            numbers_seen.append(cell)
            for k_num in ("val0", "val1", "val2", "final_answer", "ans_small"):
                if isinstance(extra.get(k_num), int):
                    numbers_seen.append(int(extra[k_num]))

        for it in getattr(pg, "items", []) or []:
            total_items += 1
            prompt = str(it.get("prompt") or it.get("clue") or "")
            texts.append(prompt.lower())

            if isinstance(it.get("visual"), dict) or kind in ("word_problem", "logic_grid", "maze_path"):
                visual_count += 1

            vis = it.get("visual") if isinstance(it.get("visual"), dict) else {}
            op_sym = str(vis.get("op") or it.get("op_sym") or "")
            if op_sym == "+" or re.search(r"\btogether\b|\bplus\b|\badd\b", prompt, flags=re.I):
                add_count += 1
            elif op_sym == "-" or re.search(r"\bleft\b|\bgives\b|\bminus\b|\bsubtract\b", prompt, flags=re.I):
                sub_count += 1

            for fld in ("left_n", "right_n", "a", "b", "total", "take"):
                if isinstance(it.get(fld), int):
                    numbers_seen.append(int(it[fld]))
            m_ans = re.search(r"-?\d+", str(it.get("answer") or ""))
            if m_ans:
                numbers_seen.append(abs(int(m_ans.group(0))))

    full_text = " ".join(texts)
    max_num = max(numbers_seen) if numbers_seen else 10
    scores: Counter[str] = Counter()
    reasons: dict[str, str] = {}

    for subj, meta in TPT_MATH_SUBJECT_AREAS.items():
        sc = sum(1 for kw in meta["keywords"] if kw in full_text)
        reasons[subj] = meta["default_reason"]

        if subj == "Basic Operations":
            if add_count > 0 or sub_count > 0:
                sc += 5 + (1 if add_count > 0 and sub_count > 0 else 0)
                reasons[subj] = (
                    f"ตรงกับโจทย์บวก ({add_count} ข้อ) และโจทย์ลบ ({sub_count} ข้อ) ที่ปรากฏในชุดใบงาน"
                    if (add_count > 0 and sub_count > 0)
                    else f"ตรงกับโจทย์การคำนวณพื้นฐานในชุดใบงาน ({max(add_count, sub_count)} ข้อ)"
                )
        elif subj == "Numbers":
            if max_num <= 20:
                sc += 4
                within_cap = 10 if max_num <= 10 else 20
                reasons[subj] = f"ตัวเลขในใบงานอยู่ในช่วงไม่เกิน {within_cap} (สูงสุด {max_num}) เหมาะกับการนับและจัดการจำนวน"
            else:
                sc += 2
                reasons[subj] = f"มีการใช้ตัวเลขสูงสุด {max_num} ในโจทย์และการนับจำนวน"
        elif subj == "Arithmetic" and total_items > 0:
            sc += 3
            reasons[subj] = f"มีโจทย์คำนวณรวม {total_items} ข้อใน {len(pages or [])} หน้าสำหรับฝึกเลขคณิต"
        elif subj == "Mental Math" and max_num <= 12:
            sc += 2
            reasons[subj] = f"ตัวเลขสูงสุด {max_num} ไม่ซับซ้อน ช่วยฝึกคิดเลขและนึกภาพตามจำนวน"
        elif subj == "Math Test Prep" and ("exact answer" in full_text or "read each" in full_text):
            sc += 2
            reasons[subj] = "มีคำสั่งให้อ่านโจทย์และเขียนคำตอบที่ถูกต้องแบบใบงานฝึกทักษะ"
        elif subj == "Other (Math)" and ("logic_grid" in kinds_seen or "maze_path" in kinds_seen):
            sc += 3
            reasons[subj] = "มีหน้าแบบฝึกหัดแนว Logic Clues หรือ Number Maze นอกเหนือจากโจทย์เลขทั่วไป"

        scores[subj] = sc

    priority_order = list(TPT_MATH_SUBJECT_AREAS.keys())
    ranked = sorted([s for s, v in scores.items() if v > 0], key=lambda s: (-scores[s], priority_order.index(s)))
    selected = ranked[:max_select]
    for fallback_s in ("Basic Operations", "Numbers", "Arithmetic"):
        if len(selected) >= max_select:
            break
        if fallback_s not in selected:
            selected.append(fallback_s)

    return {
        "selected": selected,
        "details": [{"subject": s, "score": scores[s], "reason": reasons[s]} for s in selected],
        "stats": {
            "pages": len(pages or []),
            "total_items": total_items,
            "add_count": add_count,
            "sub_count": sub_count,
            "max_number": max_num,
            "visual_count": visual_count,
            "kinds": dict(kinds_seen),
        },
    }


def build_tpt_listing_metadata(pages: list, cfg) -> dict[str, Any]:
    grade_tag = _grade_tag(cfg)
    diff = str(getattr(cfg, "difficulty", "Medium") or "Medium")
    analysis = analyze_pages_for_tpt(pages, max_select=3)
    st_info = analysis["stats"]
    selected_subjects = analysis["selected"]

    num_pages = max(1, int(st_info["pages"]))
    max_n = int(st_info["max_number"])
    within_bound = 10 if max_n <= 10 else (20 if max_n <= 20 else max_n)

    grade_map_tpt = {
        "Pre-K": "Pre-K & Kindergarten",
        "Kindergarten": "Kindergarten & 1st Grade",
        "Grade 1": "1st & 2nd Grade",
        "Grade 2": "2nd & 3rd Grade",
        "Grade 3": "3rd & 4th Grade",
    }
    grade_label = grade_map_tpt.get(grade_tag, grade_tag)

    kinds_dict = st_info.get("kinds") or {}
    if set(kinds_dict.keys()) == {"word_problem"}:
        topic_noun = "Story Word Problems"
    elif set(kinds_dict.keys()) == {"logic_grid"}:
        topic_noun = "Logic Puzzles"
    elif set(kinds_dict.keys()) == {"maze_path"}:
        topic_noun = "Number Maze Worksheets"
    else:
        topic_noun = "Math Worksheets"

    if st_info["add_count"] > 0 and st_info["sub_count"] > 0:
        op_phrase = "Addition & Subtraction "
    elif st_info["add_count"] > 0:
        op_phrase = "Addition "
    elif st_info["sub_count"] > 0:
        op_phrase = "Subtraction "
    else:
        op_phrase = ""

    visual_suffix = " with Visuals" if st_info["visual_count"] > 0 else ""
    title = _safe_ascii_label(
        f"{grade_label} {op_phrase}{topic_noun} Within {within_bound}{visual_suffix} ({diff})",
        f"{grade_label} Math Worksheets ({diff})",
    )

    op_line = (
        f"- Mix of addition ({st_info['add_count']} items) and subtraction ({st_info['sub_count']} items) within {within_bound}"
        if (st_info["add_count"] > 0 and st_info["sub_count"] > 0)
        else f"- {op_phrase.strip() or 'Math'} practice problems within {within_bound}"
    )
    visual_line = (
        "- Visual counting strips and picture supports to help students count and solve independently\n"
        if st_info["visual_count"] > 0
        else ""
    )
    subject_match_lines = "\n".join(f"- {d['subject']}: {d['reason']}" for d in analysis["details"])

    description = (
        f"Support young learners with this {num_pages}-page printable packet (plus {num_pages}-page Answer Key) "
        f"in {diff} level, tailored for {grade_label} ({grade_tag} curriculum alignment).\n\n"
        f"What's Included:\n"
        f"- {num_pages} Student Worksheet Pages (8.5\" x 11\", {diff} Level)\n"
        f"- {st_info['total_items']} total practice items across {num_pages} pages\n"
        f"{op_line}\n"
        f"{visual_line}"
        f"- {num_pages}-Page Complete Answer Key for quick checking\n\n"
        f"Recommended TPT Subject Areas (Up to 3):\n"
        f"{subject_match_lines}\n\n"
        f"Great For:\n"
        f"- {grade_label} Math Centers & Stations\n"
        f"- Morning Work, Homework & Small Group Practice\n"
        f"- No-Prep Printable Review & Sub Plans"
    )

    return {
        "subject_areas": selected_subjects,
        "analysis": analysis,
        "title": title,
        "description": description,
    }


def _sync_tpt_metadata_to_session(pages: list, cfg) -> dict[str, Any]:
    meta = build_tpt_listing_metadata(pages, cfg)
    try:
        st.session_state["tpt_listing_meta"] = meta
    except Exception:
        pass
    return meta


def _build_word_problem_item(idx: int, src, grade_tag: str, difficulty: str, rng: random.Random, variant_salt: int = 0) -> dict:
    label = _clean_src_name(src, rng)
    _, high = _grade_bounds(grade_tag, difficulty)
    pick_mode = (idx + variant_salt + rng.randint(0, 3)) % 3
    visual_data: dict | None = None

    if grade_tag == "Pre-K":
        hi = min(5, max(3, high))
        a = rng.randint(1, max(1, hi - 1))
        b = 1 if difficulty == "Easy" else rng.randint(1, max(1, hi - a))
        if pick_mode == 0:
            prompt = f"{label} has {a} {_pluralize_noun('sticker', a)} and gets {b} more. How many in all?"
            ans = str(a + b)
            visual_data = {"op": "+", "a": a, "b": b}
        elif pick_mode == 1:
            tot = max(2, min(5, a + b))
            take = 1 if difficulty != "Challenge" else rng.randint(1, tot - 1)
            verb = "leaves" if take == 1 else "leave"
            prompt = f"There are {tot} {_pluralize_noun(label, tot)}. {take} {verb}. How many stay?"
            ans = str(tot - take)
            visual_data = {"op": "-", "total": tot, "take": take}
        else:
            prompt = f"Count {a} {_pluralize_noun(label, a)} and add {b} more. What is the total?"
            ans = str(a + b)
            visual_data = {"op": "+", "a": a, "b": b}
    elif grade_tag == "Kindergarten":
        hi = min(10, max(5, high))
        a = rng.randint(1, max(2, hi - 2))
        b = rng.randint(1, max(1, hi - a))
        if pick_mode == 0:
            prompt = f"{label} finds {a} {_pluralize_noun('apple', a)} in the morning and {b} in the afternoon. Total?"
            ans = str(a + b)
            visual_data = {"op": "+", "a": a, "b": b}
        elif pick_mode == 1:
            tot = rng.randint(max(4, a + 1), hi)
            take = rng.randint(1, tot - 1)
            prompt = f"{label} has {tot} {_pluralize_noun('shell', tot)} and gives {take} to a friend. How many left?"
            ans = str(tot - take)
            visual_data = {"op": "-", "total": tot, "take": take}
        else:
            prompt = f"One group has {a} {_pluralize_noun(label, a)} and another has {b}. How many together?"
            ans = str(a + b)
            visual_data = {"op": "+", "a": a, "b": b}
    elif grade_tag == "Grade 1":
        hi = min(20, max(10, high))
        if pick_mode == 0:
            a = rng.randint(2, max(3, hi - 2))
            b = rng.randint(1, hi - a)
            prompt = f"{label} collects {a} {_pluralize_noun('card', a)}, then wins {b} more. How many cards now?"
            ans = str(a + b)
        elif pick_mode == 1:
            tot = rng.randint(8, hi)
            part = rng.randint(2, tot - 2)
            prompt = f"There are {tot} {label} toys. {part} are red and the rest are blue. How many blue?"
            ans = str(tot - part)
        else:
            target = rng.randint(6, hi)
            known = rng.randint(2, target - 2)
            prompt = f"{label} needs {target} {_pluralize_noun('star', target)} and has {known}. How many more are needed?"
            ans = str(target - known)
    elif grade_tag == "Grade 2":
        hi = min(60, max(25, high))
        a = rng.randint(10, max(12, hi // 2))
        b = rng.randint(5, max(8, hi // 3))
        c = rng.randint(2, max(4, min(15, (a + b) // 2)))
        prompt = f"{label} scores {a} points, gains {b} more, then loses {c}. Final score?" if pick_mode == 0 else (
            f"A box has {a} {label} blocks. {b} are added and {c} are put away. Left?" if pick_mode == 1
            else f"{label} saves {a} coins, earns {b} coins, then spends {c}. Coins left?"
        )
        ans = str(a + b - c)
    else:
        hi = min(100, max(50, high))
        a = rng.randint(20, max(25, hi // 2))
        b = rng.randint(12, max(18, hi // 3))
        c = rng.randint(5, max(10, (a + b) // 3))
        prompt = f"A library has {a} {label} books, gets {b} new ones, and lends {c}. Total now?" if pick_mode == 0 else (
            f"{label} packs {a} + {b} stickers and gives away {c} stickers. How many remain?" if pick_mode == 1
            else f"Start with {a}, add {b}, then subtract {c}. What number do you get?"
        )
        ans = str(a + b - c)

    out = {"idx": idx, "kind": "word_problem", "src": src, "prompt": _safe_ascii_label(prompt, f"{label} has 2 apples and gets 3 more. Total?"), "answer": str(ans)}
    if visual_data:
        out["visual"] = visual_data
    return out


def _ensure_word_problem_item(item: dict, idx: int) -> dict:
    fixed = copy.deepcopy(item)
    src = fixed.get("src")
    seed_val = sum(ord(ch) for ch in str(fixed.get("answer") or "")) + idx * 97
    rng = random.Random(seed_val)
    label = _clean_src_name(src, rng)
    try:
        ans_num = int(str(fixed.get("answer") or "5").strip())
    except Exception:
        ans_num = rng.randint(3, 9)

    vis = fixed.get("visual") if isinstance(fixed.get("visual"), dict) else None
    if vis and vis.get("op") == "+":
        a = int(vis.get("a", max(1, ans_num // 2)))
        b = int(vis.get("b", max(1, ans_num - a)))
        fixed["answer"] = str(a + b)
        fixed["prompt"] = f"One group has {a} {_pluralize_noun(label, a)} and another has {b}. How many together?"
        return fixed
    if vis and vis.get("op") == "-":
        tot = int(vis.get("total", max(ans_num + 1, 4)))
        take = int(vis.get("take", max(1, tot - ans_num)))
        fixed["answer"] = str(tot - take)
        fixed["prompt"] = f"{label} has {tot} {_pluralize_noun('shell', tot)} and gives {take} to a friend. How many left?"
        return fixed

    prompt_now = _safe_ascii_label(str(fixed.get("prompt") or ""), "")
    if prompt_now and prompt_now.lower() != "solve the story problem.":
        fixed["prompt"] = prompt_now
        return fixed

    a = rng.randint(1, max(1, ans_num - 1)) if ans_num >= 2 else 1
    b = max(1, ans_num - a)
    fixed["prompt"] = f"One group has {a} {_pluralize_noun(label, a)} and another has {b}. How many together?"
    fixed["visual"] = {"op": "+", "a": a, "b": b}
    fixed["answer"] = str(a + b)
    return fixed


def _build_visual_logizz_page(page, cfg, pool, rng: random.Random, variant_salt: int):
    grade_tag = _grade_tag(cfg)
    max_val = 4 if grade_tag == "Pre-K" else (6 if grade_tag == "Kindergarten" else (9 if grade_tag == "Grade 1" else 12))
    srcs = wg.pick_unique_sources(3, rng, pool)
    vals = rng.sample(range(1, max_val + 1), 3)
    v0, v1, v2 = vals[0], vals[1], vals[2]
    style_idx = (variant_salt + rng.randint(0, 2)) % 3

    if style_idx == 0:
        eq_pattern = (variant_salt + rng.randint(0, 3)) % 4
        raw_eqs = [[0, 0, 0], [0, 1, 1], [1, 2, 2]] if eq_pattern == 0 else (
            [[0, 0], [0, 1], [0, 1, 2]] if eq_pattern == 1 else (
                [[1, 1], [2, 2], [0, 1, 2]] if eq_pattern == 2 else [[1, 1, 1], [0, 1], [0, 2, 2]]
            )
        )
        eqs = []
        for slots in raw_eqs:
            s_copy = list(slots)
            rng.shuffle(s_copy)
            eqs.append({"slots": s_copy, "total": sum(vals[s] for s in s_copy)})
        final_ans = v0 + v1 + v2
        page.extra = {"logizz_style": "equation", "eq_pattern": eq_pattern, "srcs": srcs, "vals": vals, "equations": eqs, "final_answer": final_ans}
        page.items = [{"idx": i + 1, "kind": "logic_grid", "src": srcs[i], "answer": str(vals[i])} for i in range(3)] + [
            {"idx": 4, "kind": "logic_grid", "src": srcs[0], "answer": str(final_ans)}
        ]
    elif style_idx == 1:
        pattern = [[0, 0, 0, 0], [0, 1, 1, 0], [1, 2, 2, 1], [0, 1, 2, 0]]
        row_order, col_order = [0, 1, 2, 3], [0, 1, 2, 3]
        rng.shuffle(row_order)
        rng.shuffle(col_order)
        grid_idx = [[pattern[r][c] for c in col_order] for r in row_order]
        page.extra = {
            "logizz_style": "grid_4x4",
            "srcs": srcs,
            "vals": vals,
            "grid_idx": grid_idx,
            "row_sums": [sum(vals[cell] for cell in r_list) for r_list in grid_idx],
            "col_sums": [sum(vals[grid_idx[r][c]] for r in range(4)) for c in range(4)],
        }
        page.items = [{"idx": i + 1, "kind": "logic_grid", "src": srcs[i], "answer": str(vals[i])} for i in range(3)]
    else:
        base_unit = rng.randint(1, 2) if grade_tag in ("Pre-K", "Kindergarten") else rng.randint(2, 4)
        val2, val1, val0 = base_unit, base_unit * 2, base_unit * 4
        scales = [
            {"left": [2], "right_imgs": [], "right_num": val2, "note_val": val2},
            {"left": [1], "right_imgs": [2, 2], "right_num": None, "note_val": val1},
            {"left": [0], "right_imgs": [1, 1], "right_num": None, "note_val": val0},
        ]
        ans_small = val0 + val1 + val2
        page.extra = {"logizz_style": "scale", "srcs": srcs, "scales": scales, "val0": val0, "val1": val1, "val2": val2, "ans_small": ans_small}
        page.items = [{"idx": 1, "kind": "logic_grid", "src": srcs[0], "answer": str(ans_small)}]


def _build_maze_grid(rows: int, cols: int, grade_tag: str, rng: random.Random, variant_salt: int = 0):
    path = [(0, 0)]
    r = c = 0
    while r < rows - 1 or c < cols - 1:
        moves = []
        if r < rows - 1:
            moves.append((r + 1, c))
        if c < cols - 1:
            moves.append((r, c + 1))
        r, c = rng.choice(moves)
        path.append((r, c))
    path_set = set(path)
    rule_kind = 0 if grade_tag == "Pre-K" else ((variant_salt + rng.randint(0, 2)) % 3)
    if rule_kind == 0:
        good_pool, bad_pool = [2, 4, 6, 8, 10], [1, 3, 5, 7, 9]
        rule_text = "Maze Rule: Follow EVEN numbers from START to END"
    elif rule_kind == 1:
        good_pool, bad_pool = [1, 3, 5, 7, 9, 11], [2, 4, 6, 8, 10, 12]
        rule_text = "Maze Rule: Follow ODD numbers from START to END"
    else:
        threshold = 5 if grade_tag == "Kindergarten" else 10
        good_pool = [threshold + k for k in (1, 2, 3, 5, 8)]
        bad_pool = [max(1, threshold - k) for k in (1, 2, 3, 4)]
        rule_text = f"Maze Rule: Follow numbers GREATER than {threshold} from START to END"
    grid = [[rng.choice(good_pool if (rr, cc) in path_set else bad_pool) for cc in range(cols)] for rr in range(rows)]
    return grid, path, path_set, rule_text


def _recompute_item_answer_100pct(item: dict, page_kind: str, page_extra: dict | None = None) -> dict:
    fixed = copy.deepcopy(item)
    kind = str(fixed.get("kind") or page_kind or "")
    if kind == "word_problem":
        return _ensure_word_problem_item(fixed, int(fixed.get("idx", 1)))
    if kind == "logic_grid" and page_extra:
        style = page_extra.get("logizz_style")
        if style in ("equation", "grid_4x4") and "vals" in page_extra:
            vals = list(page_extra["vals"])
            idx_zero = int(fixed.get("idx", 1)) - 1
            fixed["answer"] = str(vals[idx_zero]) if 0 <= idx_zero < len(vals) else str(sum(vals))
            return fixed
        if style == "scale":
            fixed["answer"] = str(page_extra.get("ans_small", int(page_extra.get("val0", 8)) + int(page_extra.get("val1", 4)) + int(page_extra.get("val2", 2))))
            return fixed
    if "left_n" in fixed and "right_n" in fixed and kind not in ("word_problem", "logic_grid", "maze_path"):
        ln, rn = int(fixed["left_n"]), int(fixed["right_n"])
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
    return fixed


def _verify_and_fix_packet_100pct(pages: list) -> list:
    out = []
    for p in pages:
        pg = copy.deepcopy(p)
        pg.title = _safe_ascii_label(getattr(pg, "title", ""), "Math Worksheet")
        pg.instruction = _safe_ascii_label(getattr(pg, "instruction", ""), "Solve each problem carefully.")
        pg.items = [_recompute_item_answer_100pct(it, pg.format_kind, getattr(pg, "extra", None)) for it in getattr(pg, "items", [])]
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
            base_map[key] = (f"{start_idx + offset}. {_safe_ascii_label(title)}", _safe_ascii_label(inst), kind)
        return base_map

    wg._build_diverse_topics_for_grade = enhanced_builder
    for _, meta in wg.GRADE_LEVELS.items():
        wg.GRADE_TOPICS[_] = enhanced_builder(meta["grade_tag"])
    wg.TOPICS.clear()
    for _g_map in wg.GRADE_TOPICS.values():
        wg.TOPICS.update(_g_map)


def _patch_page_generation_and_verification():
    orig_single = wg.generate_single_page_data
    orig_packet = wg.generate_packet_data

    @wraps(orig_single)
    def enhanced_single_page(page_num, topic, cfg, pool, rng, variant_index=0, single_topic_mode=False, page_seen=None, global_seen=None, variant_offset=None):
        grade_tag = _grade_tag(cfg)
        eff_off = int(variant_offset if variant_offset is not None else getattr(cfg, "variant_offset", 0) or 0)
        set_badge = f" - Set #{eff_off + 1}" if eff_off > 0 else ""

        if single_topic_mode:
            locked_kind, locked_title, locked_inst = _resolve_single_topic_kind(topic, cfg)
            locked_cfg = copy.copy(cfg)
            locked_cfg.topic_choice = "ALL_IN_GRADE"
            locked_cfg.custom_topic = ""
            grade_map = wg.get_topics_for_grade(getattr(cfg, "grade_level", "Kindergarten (Ages 5-6)"))
            matching_key = next((k for k, (_, _, knd) in grade_map.items() if knd == locked_kind), next(iter(grade_map.keys())))
            page = orig_single(page_num, matching_key, locked_cfg, pool, rng, 0, False, page_seen, global_seen, eff_off)
            page.topic = topic
            page.format_kind = locked_kind
            page.title = _safe_ascii_label(f"{locked_title} ({grade_tag}){set_badge}")
            page.instruction = _safe_ascii_label(f"{locked_inst} - {cfg.difficulty}")
            for it in page.items:
                it["kind"] = locked_kind
        else:
            page = orig_single(page_num, topic, cfg, pool, rng, variant_index, False, page_seen, global_seen, variant_offset)

        salt = eff_off * 31 + int(variant_index or 0) * 7 + int(page_num or 1)
        if page.format_kind == "word_problem":
            n_q = 4 if grade_tag in ("Pre-K", "Kindergarten") else 5
            srcs = wg.pick_unique_sources(n_q, rng, pool)
            page.items = [_build_word_problem_item(i + 1, srcs[i], grade_tag, cfg.difficulty, rng, variant_salt=salt + i) for i in range(n_q)]
        elif page.format_kind == "logic_grid":
            _build_visual_logizz_page(page, cfg, pool, rng, variant_salt=salt)
        elif page.format_kind == "maze_path":
            rows, cols = (4, 4) if grade_tag in ("Pre-K", "Kindergarten") else (5, 5)
            grid, path, path_set, rule_text = _build_maze_grid(rows, cols, grade_tag, rng, variant_salt=salt)
            badge = wg.pick_unique_sources(1, rng, pool)[0]
            page.extra = {"rows": rows, "cols": cols, "grid": grid, "path": path, "path_set": [[r, c] for r, c in sorted(path_set)], "rule_text": rule_text}
            page.items = [{"idx": 1, "kind": "maze_path", "src": badge, "answer": f"{len(path)} steps"}]

        page.items = [_recompute_item_answer_100pct(it, page.format_kind, getattr(page, "extra", None)) for it in page.items]
        return page

    @wraps(orig_packet)
    def enhanced_packet(cfg, categories_map, variant_offset=None):
        pages = orig_packet(cfg, categories_map, variant_offset=variant_offset)
        verified_pages = _verify_and_fix_packet_100pct(pages)
        _sync_tpt_metadata_to_session(verified_pages, cfg)
        return verified_pages

    wg.generate_single_page_data = enhanced_single_page
    wg.generate_packet_data = enhanced_packet


def _patch_pdf_renderer_for_new_formats():
    orig_render_items = wg.render_page_items

    @wraps(orig_render_items)
    def enhanced_render_items(c: canvas.Canvas, x, top_y, w, h, page, is_answer_overlay=False, font_name="Helvetica-Bold"):
        kind = getattr(page, "format_kind", "")
        accent = colors.HexColor(page.accent_hex)
        tint = colors.HexColor(page.tint_hex)
        safe_font = font_name if font_name in ("Helvetica-Bold", "Helvetica", "Times-Bold", "Courier-Bold") else "Helvetica-Bold"

        if kind == "word_problem":
            rows = max(1, len(page.items))
            gap = 10.0
            rh = (h - gap * max(0, rows - 1)) / rows
            for idx, raw_item in enumerate(page.items):
                item = _ensure_word_problem_item(raw_item, idx + 1)
                ry = top_y - (idx + 1) * rh - idx * gap
                c.saveState()
                c.setStrokeColor(accent)
                c.setFillColor(colors.white if idx % 2 == 0 else tint)
                c.roundRect(x, ry, w, rh, radius=10, stroke=1, fill=1)
                lines = textwrap.wrap(_safe_ascii_label(str(item.get("prompt") or "")), width=58)[:2]
                c.setFillColor(colors.HexColor("#0F172A"))
                c.setFont(safe_font, 12.0)
                for li, ln in enumerate(lines):
                    c.drawString(x + 16, ry + rh - 26 - li * 16, ln)
                wg.draw_answer_box(c, x + w - 96, ry + (rh - 38) / 2.0, 82, 38, accent, "Answer", overlay_answer=str(item.get("answer", "")) if is_answer_overlay else None, font_name=safe_font)
                c.restoreState()
            return

        if kind == "maze_path":
            extra = getattr(page, "extra", {}) or {}
            grid = extra.get("grid") or [[2, 1], [4, 6]]
            path_set = {tuple(pair) for pair in (extra.get("path_set") or [])}
            rows, cols = max(1, len(grid)), max(1, len(grid[0]))
            cell_sz = min(max(40.0, (w - 28.0) / cols), max(40.0, (h - 42.0) / rows))
            gx0 = x + (w - cell_sz * cols) / 2.0
            gy_top = top_y - 26.0
            for r in range(rows):
                for col in range(cols):
                    cx, cy = gx0 + col * cell_sz, gy_top - (r + 1) * cell_sz
                    on_ans = is_answer_overlay and ((r, col) in path_set)
                    c.setStrokeColor(colors.HexColor("#DC2626") if on_ans else accent)
                    c.setFillColor(colors.HexColor("#FEF2F2") if on_ans else colors.white)
                    c.rect(cx, cy, cell_sz, cell_sz, stroke=1, fill=1)
                    c.setFillColor(colors.HexColor("#0F172A"))
                    c.setFont(safe_font, 14.0)
                    c.drawCentredString(cx + cell_sz / 2.0, cy + cell_sz / 2.0 - 4.5, str(grid[r][col]))
            return

        orig_render_items(c, x, top_y, w, h, page, is_answer_overlay=is_answer_overlay, font_name=safe_font)

    wg.render_page_items = enhanced_render_items


def apply_studio_patches():
    if st.session_state.get("_studio_patches_applied_v11"):
        return
    _patch_topics_and_new_formats()
    _patch_page_generation_and_verification()
    _patch_pdf_renderer_for_new_formats()
    st.session_state["_studio_patches_applied_v11"] = True
