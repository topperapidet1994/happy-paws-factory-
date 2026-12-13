import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from worksheet_generator import GRADE_LEVELS, PageData, WorksheetConfig

try:
    from google import genai
    from google.genai import types as genai_types
except Exception:
    genai = None
    genai_types = None


@dataclass
class CoverDesignPlan:
    headline: str = "Math Skill Pack"
    subheadline: str = "No Prep Printable Worksheets"
    badge_text: str = "NO PREP"
    bg_top_rgb: tuple[int, int, int] = (146, 218, 128)
    bg_bot_rgb: tuple[int, int, int] = (104, 190, 96)
    accent_rgb: tuple[int, int, int] = (9, 126, 122)
    style_notes: str = "Clean bright educational cover with 3 angled worksheet previews and clear page count badge."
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


def _discover_available_gemini_models(api_key: str) -> list[str]:
    """ดึงรายชื่อโมเดลที่ API key นี้ใช้งานได้จริงผ่าน ListModels"""
    clean_key = (api_key or "").strip()
    if not clean_key:
        return []

    preferred_order = [
        "gemini-2.5-flash",
        "gemini-2.5-flash-lite",
        "gemini-2.0-flash",
        "gemini-2.0-flash-lite",
        "gemini-1.5-flash",
        "gemini-1.5-pro",
    ]
    found: list[str] = []

    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={clean_key}"
        req = urllib.request.Request(url, headers={"User-Agent": "HappyPawsStreamlitApp"}, method="GET")
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = json.loads(resp.read().decode("utf-8"))

        supported_models: list[str] = []
        for m in raw.get("models", []):
            name_raw = str(m.get("name", ""))
            short_name = name_raw.replace("models/", "", 1).strip()
            methods = m.get("supportedGenerationMethods") or []
            if short_name and (not methods or "generateContent" in methods):
                supported_models.append(short_name)

        for pref in preferred_order:
            if pref in supported_models and pref not in found:
                found.append(pref)

        for m_name in supported_models:
            if "gemini" in m_name.lower() and "embedding" not in m_name.lower() and m_name not in found:
                found.append(m_name)
    except Exception:
        pass

    for pref in preferred_order:
        if pref not in found:
            found.append(pref)

    return found


def _post_gemini_rest(model_name: str, api_key: str, prompt: str, json_mode: bool = False) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
    gen_cfg: dict[str, Any] = {
        "temperature": 0.0 if not json_mode else 0.35,
        "maxOutputTokens": 64 if not json_mode else 1200,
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
    """ทดสอบและหาโมเดล Gemini ที่ใช้งานได้จริง แล้วแคชไว้ใน session"""
    clean_key = (api_key or "").strip()
    if not clean_key:
        return False, "gemini-2.5-flash", "ยังไม่ได้กรอก GEMINI_API_KEY"

    candidate_models = _discover_available_gemini_models(clean_key)
    last_err = ""

    for model_name in candidate_models:
        if genai is not None and genai_types is not None:
            try:
                client = genai.Client(api_key=clean_key)
                resp = client.models.generate_content(
                    model=model_name,
                    contents="Reply with OK only.",
                    config=genai_types.GenerateContentConfig(temperature=0.0, max_output_tokens=10),
                )
                if (resp.text or "").strip():
                    return True, model_name, f"เชื่อมต่อ {model_name} สำเร็จ (แคชการเชื่อมต่อไว้แล้ว)"
            except Exception as e_sdk:
                last_err = str(e_sdk)

        try:
            txt = _post_gemini_rest(model_name, clean_key, "Reply with OK only.", json_mode=False)
            if txt:
                return True, model_name, f"เชื่อมต่อ {model_name} สำเร็จ (แคชการเชื่อมต่อไว้แล้ว)"
        except urllib.error.HTTPError as e_http:
            last_err = f"HTTP {e_http.code}: {e_http.reason}"
        except Exception as e_rest:
            last_err = str(e_rest)

    return False, "gemini-2.5-flash", f"เชื่อมต่อไม่สำเร็จ ({last_err or 'ไม่พบโมเดลที่พร้อมใช้งาน'})"


def _call_gemini_json(prompt: str, api_key: str, model_name: str = "gemini-2.5-flash") -> dict[str, Any] | None:
    clean_key = (api_key or "").strip()
    if not clean_key:
        return None

    models_to_try = [model_name] + [m for m in _discover_available_gemini_models(clean_key) if m != model_name]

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
                        temperature=0.35,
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


def generate_gemini_cover_and_listing(
    cfg: WorksheetConfig,
    pages: list[PageData],
    api_key: str,
    model_name: str = "gemini-2.5-flash",
    custom_theme_note: str = "",
) -> tuple[CoverDesignPlan, ListingDesignPlan]:
    """ให้ Gemini ออกแบบแนวคิดภาพปก + ชื่อเรื่อง + รายละเอียดมาตรฐาน TpT"""
    grade_tag = GRADE_LEVELS.get(cfg.grade_level, GRADE_LEVELS["Kindergarten (Ages 5-6)"])["grade_tag"]
    topics_sample = []
    for p in pages:
        clean_t = p.title.split(" — ")[0].split(" (Page")[0].split(" • ")[0]
        if clean_t not in topics_sample:
            topics_sample.append(clean_t)

    default_cover = CoverDesignPlan(
        headline=f"{grade_tag} Math",
        subheadline=f"{cfg.difficulty} Skill Pack",
        badge_text="NO PREP",
        bg_top_rgb=(146, 218, 128),
        bg_bot_rgb=(104, 190, 96),
        accent_rgb=(9, 126, 122),
        style_notes="Bright kid-friendly educational cover with clear title, page count badge, and 3 worksheet previews.",
        source="Standard Local Design",
    )

    topics_bullet = "\n".join(f"• {t}" for t in topics_sample[:15])
    if len(topics_sample) > 15:
        topics_bullet += f"\n• ...and {len(topics_sample) - 15} more varied math activities"

    default_listing = ListingDesignPlan(
        title=(
            f"{grade_tag} Math No Prep Printable Worksheets | {len(pages)} Pages {cfg.difficulty} "
            f"(Answer Key)"
        )[:100],
        tags=", ".join([
            "no prep printable",
            f"{grade_tag.lower()} math",
            f"{grade_tag.lower()} worksheets",
            "math worksheets",
            "printable worksheets",
            "morning work",
            "math centers",
            "homeschool math",
            "answer key included",
            cfg.difficulty.lower(),
        ]),
        description=(
            f"Save prep time with these No Prep Printable {grade_tag} Math Worksheets "
            f"({len(pages)} worksheet pages, {cfg.difficulty} level) plus a matching Answer Key, "
            f'formatted on standard 8.5" x 11" US Letter pages.\n\n'
            f"WHAT IS INCLUDED ({len(pages)} WORKSHEET PAGES + ANSWER KEY):\n"
            f"{topics_bullet}\n"
            f"• Full Answer Key matching every worksheet page\n\n"
            f"KEY FEATURES:\n"
            f'• Ready-to-print 8.5" x 11" US Letter worksheets\n'
            f"• Clean layouts, varied practice sets, and verified answers\n"
            f"• Great for morning work, math centers, small groups, homework, and sub plans"
        ),
        source="Standard Local Design",
    )

    if not (api_key or "").strip():
        return default_cover, default_listing

    prompt = f"""You are an experienced Teachers Pay Teachers (TpT) educational product designer for brand "Happy Paws Learning".
Create a standardized cover design plan and TpT listing copy for this worksheet packet:
- Grade Level: {cfg.grade_level} ({grade_tag})
- Difficulty: {cfg.difficulty}
- Total Worksheet Pages: {len(pages)}
- Frame Style: {cfg.frame_style}
- Topics included: {", ".join(topics_sample[:12])}
- Extra design note from teacher: {custom_theme_note or "None"}

Return ONLY valid JSON (no markdown code fences) with these exact keys:
{{
  "cover_headline": "short catchy cover title (max 28 chars)",
  "cover_subheadline": "short subtitle (max 32 chars)",
  "cover_badge": "short pill badge (max 14 chars, e.g. NO PREP)",
  "bg_top_rgb": [r, g, b],
  "bg_bot_rgb": [r, g, b],
  "accent_rgb": [r, g, b],
  "cover_style_notes": "1 concise sentence describing visual composition",
  "tpt_title": "SEO-friendly TpT title (max 100 chars)",
  "tpt_tags": "10 comma-separated TpT tags in lowercase",
  "tpt_description": "well-structured TpT product description with WHAT IS INCLUDED and KEY FEATURES"
}}"""

    parsed = _call_gemini_json(prompt, api_key=api_key, model_name=model_name)
    if not isinstance(parsed, dict):
        return default_cover, default_listing

    cover_plan = CoverDesignPlan(
        headline=str(parsed.get("cover_headline") or default_cover.headline).strip()[:32],
        subheadline=str(parsed.get("cover_subheadline") or default_cover.subheadline).strip()[:36],
        badge_text=str(parsed.get("cover_badge") or default_cover.badge_text).strip()[:16],
        bg_top_rgb=_clamp_rgb(parsed.get("bg_top_rgb"), default_cover.bg_top_rgb),
        bg_bot_rgb=_clamp_rgb(parsed.get("bg_bot_rgb"), default_cover.bg_bot_rgb),
        accent_rgb=_clamp_rgb(parsed.get("accent_rgb"), default_cover.accent_rgb),
        style_notes=str(parsed.get("cover_style_notes") or default_cover.style_notes).strip(),
        source=f"Gemini ({model_name})",
    )

    raw_title = str(parsed.get("tpt_title") or default_listing.title).strip()[:100]
    raw_tags = str(parsed.get("tpt_tags") or default_listing.tags).strip()
    raw_desc = str(parsed.get("tpt_description") or default_listing.description).strip()

    listing_plan = ListingDesignPlan(
        title=raw_title or default_listing.title,
        tags=raw_tags or default_listing.tags,
        description=raw_desc or default_listing.description,
        source=f"Gemini ({model_name})",
    )
    return cover_plan, listing_plan


def verify_worksheet_packet(pages: list[PageData]) -> QAReport:
    """ตรวจสอบความถูกต้องของชุดใบงาน: โจทย์ซ้ำในหน้าเดียว คำตอบคณิตศาสตร์ และความครบถ้วนของข้อมูล"""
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
