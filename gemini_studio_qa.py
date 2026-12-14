import io
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from PIL import Image
from worksheet_generator import GRADE_LEVELS, PageData, WorksheetConfig

try:
    from google import genai
    from google.genai import types as genai_types
except Exception:
    genai = None
    genai_types = None

LATEST_GEMINI_MODEL = "gemini-4-hydrogen"
LATEST_MODEL_CANDIDATES = [
    "gemini-4-hydrogen",
    "gemini-4-neon",
    "gemini-4-carbon",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
]
IMAGE_GEN_MODELS = [
    "imagen-4.0-generate-001",
    "gemini-4-hydrogen",
    "gemini-4-neon",
]


@dataclass
class CoverDesignPlan:
    headline: str = "NUMBER OF THE DAY"
    subheadline: str = "US Math Skill Pack"
    badge_text: str = "NO PREP"
    story_caption: str = "Detective puppy & worksheet previews ready to print!"
    bg_top_rgb: tuple[int, int, int] = (232, 248, 255)
    bg_bot_rgb: tuple[int, int, int] = (214, 242, 255)
    accent_rgb: tuple[int, int, int] = (14, 138, 134)
    style_notes: str = "Bold outlined TpT title, starburst NO PREP badge, overlapping worksheet cards, page count star, and detective puppy mascot."
    source: str = "Standard Local Design"


@dataclass
class ListingDesignPlan:
    title: str
    tags: str
    description: str
    source: str = "Standard Local Design"


@dataclass
class QAReport:
    passed: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    checked_pages: int = 0
    checked_items: int = 0


def _filter_non_25_models(model_names: list[str]) -> list[str]:
    out: list[str] = []
    for raw in model_names:
        clean = str(raw or "").replace("models/", "", 1).strip()
        if not clean:
            continue
        low = clean.lower()
        if "2.5" in low or "2.0" in low or "1.5" in low or "embedding" in low:
            continue
        if clean not in out:
            out.append(clean)
    for m in LATEST_MODEL_CANDIDATES:
        if m not in out:
            out.append(m)
    return out


def _discover_available_gemini_models(api_key: str) -> list[str]:
    clean_key = (api_key or "").strip()
    if not clean_key:
        return list(LATEST_MODEL_CANDIDATES)

    discovered: list[str] = []
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={clean_key}"
        req = urllib.request.Request(url, headers={"User-Agent": "HappyPawsStreamlitApp"}, method="GET")
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = json.loads(resp.read().decode("utf-8"))

        for m in raw.get("models", []):
            name_raw = str(m.get("name", ""))
            short_name = name_raw.replace("models/", "", 1).strip()
            methods = m.get("supportedGenerationMethods") or []
            if short_name and (not methods or "generateContent" in methods or "predict" in methods):
                discovered.append(short_name)
    except Exception:
        pass

    return _filter_non_25_models(discovered)


def _post_gemini_rest(model_name: str, api_key: str, prompt: str, json_mode: bool = False) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
    gen_cfg: dict[str, Any] = {
        "temperature": 0.4 if json_mode else 0.0,
        "maxOutputTokens": 1800 if json_mode else 32,
    }
    if json_mode:
        gen_cfg["responseMimeType"] = "application/json"

    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": gen_cfg,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        res_json = json.loads(resp.read().decode("utf-8"))

    cands = res_json.get("candidates") or []
    if not cands:
        raise RuntimeError("Empty candidates from Gemini API")
    parts = (cands[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()


def test_and_cache_gemini_connection(api_key: str) -> tuple[bool, str, str]:
    clean_key = (api_key or "").strip()
    if not clean_key:
        return False, LATEST_GEMINI_MODEL, "ยังไม่ได้กรอก GEMINI_API_KEY"

    candidate_models = _discover_available_gemini_models(clean_key)
    last_err = ""

    for model_name in candidate_models:
        if genai is not None and genai_types is not None:
            try:
                client = genai.Client(api_key=clean_key)
                resp = client.models.generate_content(
                    model=model_name,
                    contents="Reply with OK only.",
                    config=genai_types.GenerateContentConfig(temperature=0.0, max_output_tokens=16),
                )
                if (resp.text or "").strip():
                    return True, model_name, f"เชื่อมต่อ {model_name} สำเร็จ (จำ API Key และโมเดลไว้แล้ว)"
            except Exception as e_sdk:
                last_err = str(e_sdk)

        try:
            txt = _post_gemini_rest(model_name, clean_key, "Reply with OK only.", json_mode=False)
            if txt:
                return True, model_name, f"เชื่อมต่อ {model_name} สำเร็จ (จำ API Key และโมเดลไว้แล้ว)"
        except urllib.error.HTTPError as e_http:
            last_err = f"HTTP {e_http.code}: {e_http.reason}"
        except Exception as e_rest:
            last_err = str(e_rest)

    return False, LATEST_GEMINI_MODEL, f"เชื่อมต่อไม่สำเร็จ ({last_err or 'ไม่พบโมเดลล่าสุดที่พร้อมใช้งาน'})"


def _call_gemini_json(prompt: str, api_key: str, model_name: str = LATEST_GEMINI_MODEL) -> dict[str, Any] | None:
    clean_key = (api_key or "").strip()
    if not clean_key:
        return None

    preferred_model = LATEST_GEMINI_MODEL if (not model_name or "2.5" in model_name) else model_name
    models_to_try = _filter_non_25_models([preferred_model] + _discover_available_gemini_models(clean_key))

    for m_try in models_to_try:
        raw_txt = ""
        if genai is not None and genai_types is not None:
            try:
                client = genai.Client(api_key=clean_key)
                resp = client.models.generate_content(
                    model=m_try,
                    contents=prompt,
                    config=genai_types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.45,
                    ),
                )
                raw_txt = (resp.text or "").strip()
            except Exception:
                raw_txt = ""

        if not raw_txt:
            try:
                raw_txt = _post_gemini_rest(m_try, clean_key, prompt, json_mode=True)
            except Exception:
                raw_txt = ""

        if not raw_txt:
            continue

        cleaned = raw_txt.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r"\s*```$", "", cleaned)
        try:
            parsed = json.loads(cleaned)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            continue

    return None


def _clamp_rgb(rgb_val: Any, fallback: tuple[int, int, int]) -> tuple[int, int, int]:
    if isinstance(rgb_val, (list, tuple)) and len(rgb_val) >= 3:
        try:
            return (
                max(0, min(255, int(rgb_val[0]))),
                max(0, min(255, int(rgb_val[1]))),
                max(0, min(255, int(rgb_val[2]))),
            )
        except Exception:
            pass
    return fallback


def generate_ai_cover_image_with_gemini(
    cfg: WorksheetConfig,
    pages: list[PageData],
    cover_plan: CoverDesignPlan,
    api_key: str,
    model_name: str = LATEST_GEMINI_MODEL,
    custom_prompt: str = "",
) -> tuple[bytes | None, str]:
    """สร้างภาพหน้าปก 1:1 ด้วย Gemini / Imagen ให้ตรงกับใบงาน"""
    clean_key = (api_key or "").strip()
    if not clean_key:
        return None, "ยังไม่ได้กรอก GEMINI_API_KEY"

    grade_tag = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])["grade_tag"]
    topics_list = []
    for p in pages:
        t_clean = p.title.split(" — ")[0].split(" (Page")[0].split(" • ")[0]
        if t_clean not in topics_list:
            topics_list.append(t_clean)

    img_prompt = (
        f"Square 1:1 Teachers Pay Teachers (TpT) educational product cover art for '{cover_plan.headline}' "
        f"({grade_tag} US elementary math, {len(pages)} pages, {cfg.difficulty} level). "
        f"Topics include: {', '.join(topics_list[:6])}. "
        f"Composition style: bright sky-blue/mint background, bold playful educational title '{cover_plan.headline}', "
        f"starburst badge '{cover_plan.badge_text}', page count badge '{len(pages)} PRINTABLE PAGES', "
        f"overlapping crisp worksheet preview cards, and a cute detective puppy character with magnifying glass "
        f"and 'HAPPY PAWS LEARNING' emblem. "
        f"{custom_prompt or cover_plan.story_caption}. Clean high-resolution illustration."
    )

    if genai is not None and genai_types is not None:
        client = genai.Client(api_key=clean_key)

        for img_model in ["imagen-4.0-generate-001", "imagen-3.0-generate-002"]:
            try:
                res_img = client.models.generate_images(
                    model=img_model,
                    prompt=img_prompt,
                    config=genai_types.GenerateImagesConfig(
                        number_of_images=1,
                        aspect_ratio="1:1",
                        output_mime_type="image/png",
                    ),
                )
                generated_images = getattr(res_img, "generated_images", None) or []
                for g_im in generated_images:
                    im_obj = getattr(g_im, "image", None)
                    im_bytes = getattr(im_obj, "image_bytes", None)
                    if isinstance(im_bytes, (bytes, bytearray)) and len(im_bytes) > 500:
                        with Image.open(io.BytesIO(im_bytes)) as check_im:
                            sq = check_im.convert("RGB").resize((1200, 1200), Image.Resampling.LANCZOS)
                            out_b = io.BytesIO()
                            sq.save(out_b, format="PNG")
                            return out_b.getvalue(), f"สร้างภาพหน้าปกด้วย AI ({img_model}) สำเร็จ"
            except Exception:
                continue

        gem_models = _filter_non_25_models([model_name] + _discover_available_gemini_models(clean_key))
        for gm in gem_models:
            try:
                resp = client.models.generate_content(
                    model=gm,
                    contents=img_prompt,
                    config=genai_types.GenerateContentConfig(
                        response_modalities=["IMAGE", "TEXT"],
                    ),
                )
                cands = getattr(resp, "candidates", None) or []
                for cand in cands:
                    content = getattr(cand, "content", None)
                    for part in getattr(content, "parts", None) or []:
                        inline_d = getattr(part, "inline_data", None)
                        raw_d = getattr(inline_d, "data", None)
                        if isinstance(raw_d, (bytes, bytearray)) and len(raw_d) > 500:
                            with Image.open(io.BytesIO(raw_d)) as check_im:
                                sq = check_im.convert("RGB").resize((1200, 1200), Image.Resampling.LANCZOS)
                                out_b = io.BytesIO()
                                sq.save(out_b, format="PNG")
                                return out_b.getvalue(), f"สร้างภาพหน้าปกด้วย AI ({gm}) สำเร็จ"
            except Exception:
                continue

    return None, "โมเดลสร้างภาพ AI ไม่พร้อมใช้งานสำหรับ API Key นี้ (ระบบแสดงปกสไตล์ TpT ที่จัดวางให้แทน)"


def generate_creative_math_pack_with_gemini(
    grade_level: str,
    difficulty: str,
    api_key: str,
    model_name: str = LATEST_GEMINI_MODEL,
    theme_prompt: str = "",
    num_problems: int = 12,
) -> dict[str, Any] | None:
    grade_tag = GRADE_LEVELS.get(grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])["grade_tag"]
    max_cap = (
        5 if grade_tag == "Pre-K"
        else (10 if grade_tag == "Kindergarten"
        else (15 if grade_tag == "Grade 1"
        else (20 if grade_tag == "Grade 2" else 25)))
    )
    if difficulty == "Challenge":
        max_cap = min(30, max_cap + 5)

    prompt = f"""You are a US Common Core elementary math curriculum designer for Teachers Pay Teachers (TpT).
Design an original, non-formulaic math worksheet set for:
- Grade: {grade_level} ({grade_tag}, US curriculum)
- Difficulty: {difficulty}
- Max number ceiling: {max_cap}
- Number of problems: {num_problems}
- Teacher's creative direction: {theme_prompt or "Varied US elementary addition and subtraction with distinct pairs"}

Mix addition ('+') and subtraction ('-') freely with distinct number pairs (a, b) so problems do not repeat.
Return ONLY valid JSON:
{{
  "title": "engaging US math worksheet title (max 60 chars)",
  "instruction": "clear student instruction (max 95 chars)",
  "problems": [
    {{"op": "+", "a": 4, "b": 7}},
    {{"op": "-", "a": 14, "b": 6}}
  ]
}}"""

    parsed = _call_gemini_json(prompt, api_key=api_key, model_name=model_name)
    if not isinstance(parsed, dict):
        return None

    raw_probs = parsed.get("problems")
    if not isinstance(raw_probs, list) or not raw_probs:
        return None

    clean_probs: list[dict[str, Any]] = []
    seen_pairs: set[tuple[str, int, int]] = set()
    for p in raw_probs:
        if not isinstance(p, dict):
            continue
        op = "-" if str(p.get("op", "+")).strip() == "-" else "+"
        try:
            a = int(p.get("a", 2))
            b = int(p.get("b", 1))
        except Exception:
            continue
        if op == "+":
            a = max(1, min(max_cap - 1, a))
            b = max(1, min(max(1, max_cap - a), b))
            ans = a + b
        else:
            a = max(2, min(max_cap, a))
            b = max(1, min(a - 1, b))
            ans = a - b
        pair_key = (op, a, b)
        if pair_key in seen_pairs:
            continue
        seen_pairs.add(pair_key)
        clean_probs.append({"op": op, "a": a, "b": b, "answer": str(ans)})

    if len(clean_probs) < max(4, min(8, num_problems)):
        return None

    return {
        "title": str(parsed.get("title") or f"{grade_tag} US Math Practice").strip()[:64],
        "instruction": str(parsed.get("instruction") or "Solve each problem and write your answer in the box.").strip()[:100],
        "problems": clean_probs[:num_problems],
    }


def generate_gemini_cover_and_listing(
    cfg: WorksheetConfig,
    pages: list[PageData],
    api_key: str,
    model_name: str = LATEST_GEMINI_MODEL,
    custom_theme_note: str = "",
) -> tuple[CoverDesignPlan, ListingDesignPlan]:
    grade_tag = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])["grade_tag"]
    topics_sample = []
    for p in pages:
        clean_t = p.title.split(" — ")[0].split(" (Page")[0].split(" • ")[0]
        if clean_t not in topics_sample:
            topics_sample.append(clean_t)

    default_cover = CoverDesignPlan(
        headline=f"{grade_tag.upper()} MATH",
        subheadline=f"US Common Core • {cfg.difficulty}",
        badge_text="NO PREP",
        story_caption="Hands-on US elementary math pages + answer key!",
        bg_top_rgb=(232, 248, 255),
        bg_bot_rgb=(214, 242, 255),
        accent_rgb=(14, 138, 134),
        style_notes="TpT cover matching Happy Paws Learning layout: bold outlined headline, NO PREP burst, worksheet cards, page count star, and detective puppy.",
        source="Standard Local Design",
    )

    topics_bullet = "\n".join(f"• {t}" for t in topics_sample[:15])
    if len(topics_sample) > 15:
        topics_bullet += f"\n• ...and {len(topics_sample) - 15} more US curriculum math skills"

    default_listing = ListingDesignPlan(
        title=(
            f"{grade_tag} Math No Prep Printable Worksheets | {len(pages)} Pages {cfg.difficulty} "
            f"(Answer Key)"
        )[:100],
        tags=", ".join([
            "no prep printable",
            f"{grade_tag.lower()} math",
            f"{grade_tag.lower()} worksheets",
            "common core math",
            "printable worksheets",
            "morning work",
            "math centers",
            "homeschool math",
            "answer key included",
            cfg.difficulty.lower(),
        ]),
        description=(
            f"Save prep time with these No Prep Printable {grade_tag} US Math Worksheets "
            f"({len(pages)} worksheet pages, {cfg.difficulty} level) plus a matching Answer Key, "
            f'formatted on standard 8.5" x 11" US Letter pages.\n\n'
            f"WHAT IS INCLUDED ({len(pages)} WORKSHEET PAGES + ANSWER KEY):\n"
            f"{topics_bullet}\n"
            f"• Full Answer Key matching every worksheet page\n\n"
            f"KEY FEATURES:\n"
            f'• Ready-to-print 8.5" x 11" US Letter worksheets\n'
            f"• Aligned with US elementary math skills and varied layouts\n"
            f"• Great for morning work, math centers, small groups, homework, and sub plans"
        ),
        source="Standard Local Design",
    )

    if not (api_key or "").strip():
        return default_cover, default_listing

    prompt = f"""You are a Teachers Pay Teachers (TpT) educational product designer for brand "Happy Paws Learning".
Create a cover design plan and TpT listing copy for this US elementary math worksheet packet:
- Grade Level: {cfg.grade_level} ({grade_tag})
- Difficulty: {cfg.difficulty}
- Total Worksheet Pages: {len(pages)}
- Frame Style: {cfg.frame_style}
- Font Style: {cfg.font_choice}
- US Math Topics included: {", ".join(topics_sample[:12])}
- Teacher note: {custom_theme_note or "Bright TpT cover with worksheet previews, NO PREP starburst, and detective puppy"}

Return ONLY valid JSON with these exact keys:
{{
  "cover_headline": "bold cover title (max 24 chars)",
  "cover_subheadline": "short US grade/skill subtitle (max 30 chars)",
  "cover_badge": "short badge text (max 12 chars, e.g. NO PREP)",
  "story_caption": "short caption line (max 62 chars)",
  "bg_top_rgb": [r, g, b],
  "bg_bot_rgb": [r, g, b],
  "accent_rgb": [r, g, b],
  "cover_style_notes": "1 concise sentence",
  "tpt_title": "SEO-friendly TpT title (max 100 chars)",
  "tpt_tags": "10 comma-separated TpT tags in lowercase",
  "tpt_description": "well-structured TpT product description with WHAT IS INCLUDED and KEY FEATURES"
}}"""

    parsed = _call_gemini_json(prompt, api_key=api_key, model_name=model_name)
    if not isinstance(parsed, dict):
        return default_cover, default_listing

    eff_model = LATEST_GEMINI_MODEL if "2.5" in (model_name or "") else model_name

    cover_plan = CoverDesignPlan(
        headline=str(parsed.get("cover_headline") or default_cover.headline).strip()[:28],
        subheadline=str(parsed.get("cover_subheadline") or default_cover.subheadline).strip()[:34],
        badge_text=str(parsed.get("cover_badge") or default_cover.badge_text).strip()[:14],
        story_caption=str(parsed.get("story_caption") or default_cover.story_caption).strip()[:68],
        bg_top_rgb=_clamp_rgb(parsed.get("bg_top_rgb"), default_cover.bg_top_rgb),
        bg_bot_rgb=_clamp_rgb(parsed.get("bg_bot_rgb"), default_cover.bg_bot_rgb),
        accent_rgb=_clamp_rgb(parsed.get("accent_rgb"), default_cover.accent_rgb),
        style_notes=str(parsed.get("cover_style_notes") or default_cover.style_notes).strip(),
        source=f"Gemini ({eff_model})",
    )

    listing_plan = ListingDesignPlan(
        title=str(parsed.get("tpt_title") or default_listing.title).strip()[:100] or default_listing.title,
        tags=str(parsed.get("tpt_tags") or default_listing.tags).strip() or default_listing.tags,
        description=str(parsed.get("tpt_description") or default_listing.description).strip() or default_listing.description,
        source=f"Gemini ({eff_model})",
    )
    return cover_plan, listing_plan


def verify_worksheet_packet(pages: list[PageData]) -> QAReport:
    errors: list[str] = []
    warnings: list[str] = []
    total_items = 0

    for p in pages:
        if not (p.title or "").strip():
            errors.append(f"หน้า {p.page_num}: ไม่มีหัวข้อใบงาน (Title)")
        elif len(p.title.strip()) > 95:
            warnings.append(f"หน้า {p.page_num}: หัวข้อยาว ({len(p.title)} ตัวอักษร) อาจถูกย่อหรือตัดบนหัวกระดาษ")

        if not (p.instruction or "").strip():
            errors.append(f"หน้า {p.page_num}: ไม่มีคำสั่ง (Instruction)")

        if not p.items:
            errors.append(f"หน้า {p.page_num}: ไม่มีข้อคำถามในหน้า")
            continue

        total_items += len(p.items)
        seen_signatures: set[str] = set()

        for item in p.items:
            idx = item.get("idx", "?")
            ans = str(item.get("answer", "")).strip()
            if not ans:
                errors.append(f"หน้า {p.page_num} ข้อ {idx}: ไม่มีเฉลยคำตอบ")

            if "left_n" in item and "right_n" in item:
                op_s = str(item.get("op_sym", item.get("kind", "cmp")))
                ln_v = int(item["left_n"])
                rn_v = int(item["right_n"])
                sig = f"{op_s}:{ln_v}:{rn_v}"

                if op_s == "+":
                    expected = str(ln_v + rn_v)
                    if ans != expected:
                        errors.append(f"หน้า {p.page_num} ข้อ {idx}: คำตอบบวกผิด ({ln_v} + {rn_v} ได้ {expected} แต่เฉลยเป็น {ans})")
                elif op_s == "-":
                    if ln_v < rn_v:
                        errors.append(f"หน้า {p.page_num} ข้อ {idx}: ตัวตั้งน้อยกว่าตัวลบ ({ln_v} - {rn_v})")
                    expected = str(ln_v - rn_v)
                    if ans != expected:
                        errors.append(f"หน้า {p.page_num} ข้อ {idx}: คำตอบลบผิด ({ln_v} - {rn_v} ได้ {expected} แต่เฉลยเป็น {ans})")
                elif p.format_kind == "compare_sym":
                    expected = ">" if ln_v > rn_v else ("<" if ln_v < rn_v else "=")
                    if ans != expected:
                        errors.append(f"หน้า {p.page_num} ข้อ {idx}: เครื่องหมายเปรียบเทียบผิด ({ln_v} vs {rn_v} ควรเป็น {expected})")
                elif p.format_kind == "pick_max":
                    expected = str(max(ln_v, rn_v))
                    if ans != expected:
                        errors.append(f"หน้า {p.page_num} ข้อ {idx}: ค่ามากสุดผิด ({ln_v}, {rn_v} ควรเป็น {expected})")
                elif p.format_kind == "pick_min":
                    expected = str(min(ln_v, rn_v))
                    if ans != expected:
                        errors.append(f"หน้า {p.page_num} ข้อ {idx}: ค่าน้อยสุดผิด ({ln_v}, {rn_v} ควรเป็น {expected})")

                if sig in seen_signatures:
                    warnings.append(f"หน้า {p.page_num} ข้อ {idx}: โจทย์ {ln_v} {op_s} {rn_v} ซ้ำกับข้ออื่นในหน้าเดียวกัน")
                seen_signatures.add(sig)

            elif "tokens" in item and isinstance(item["tokens"], list):
                tok_txt = " ".join(str(v) for _, v in item["tokens"] if str(v).strip())
                if tok_txt in seen_signatures:
                    warnings.append(f"หน้า {p.page_num} ข้อ {idx}: โจทย์ '{tok_txt}' ซ้ำในหน้าเดียวกัน")
                seen_signatures.add(tok_txt)

                m_mul = re.match(r"^\s*(\d+)\s*x\s*(\d+)\s*=\s*$", tok_txt)
                if m_mul:
                    exp_m = str(int(m_mul.group(1)) * int(m_mul.group(2)))
                    if ans != exp_m:
                        errors.append(f"หน้า {p.page_num} ข้อ {idx}: คำตอบคูณผิด (ควรเป็น {exp_m} แต่ได้ {ans})")

                m_add_part = re.match(r"^\s*(\d+)\s*\+\s*=\s*(\d+)\s*$", tok_txt)
                if m_add_part:
                    exp_p = str(int(m_add_part.group(2)) - int(m_add_part.group(1)))
                    if ans != exp_p:
                        errors.append(f"หน้า {p.page_num} ข้อ {idx}: ตัวไม่ทราบค่าบวกผิด (ควรเป็น {exp_p} แต่ได้ {ans})")

                m_sub_part = re.match(r"^\s*(\d+)\s*-\s*=\s*(\d+)\s*$", tok_txt)
                if m_sub_part:
                    exp_s = str(int(m_sub_part.group(1)) - int(m_sub_part.group(2)))
                    if ans != exp_s:
                        errors.append(f"หน้า {p.page_num} ข้อ {idx}: ตัวไม่ทราบค่าลบผิด (ควรเป็น {exp_s} แต่ได้ {ans})")

            elif "count" in item:
                cnt_v = int(item["count"])
                if ans != str(cnt_v):
                    errors.append(f"หน้า {p.page_num} ข้อ {idx}: จำนวนนับไม่ตรงเฉลย ({cnt_v} vs {ans})")

    return QAReport(
        passed=(len(errors) == 0),
        errors=errors,
        warnings=warnings,
        checked_pages=len(pages),
        checked_items=total_items,
    )
