import base64
import copy
import io
import json
import random
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageStat
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from worksheet_generator import (
    PALETTES,
    draw_animal_cluster,
    draw_animal_image,
    get_pool_for_categories,
    pick_unique_sources,
    register_display_font,
)

try:
    from google import genai
    from google.genai import types as genai_types
except Exception:
    genai = None
    genai_types = None


@dataclass
class CloneElement:
    """Represents a single editable layout element on a cloned worksheet page."""

    el_type: str  # "box", "answer_box", "line", "text", "number", "image", "image_group"
    x: float  # 0..1000 normalized left position
    y: float  # 0..1000 normalized top position
    w: float  # 0..1000 normalized width
    h: float  # 0..1000 normalized height
    text: str = ""
    num_val: int | None = None
    count: int = 1
    font_size: float = 12.0
    bold: bool = False
    align: str = "center"  # "left", "center", "right"
    stroke_hex: str = "#0F172A"
    fill_hex: str = ""
    dashed: bool = False
    src: tuple[str, str | None] = ("bear", None)
    crop_bytes: bytes | None = None


@dataclass
class ClonedPageTemplate:
    """Holds all elements and metadata for a single cloned worksheet page."""

    width_px: int
    height_px: int
    title: str
    border_stroke_hex: str
    elements: list[CloneElement] = field(default_factory=list)
    analysis_source: str = "Local Fallback"
    diagnostic_msg: str = ""


def _clamp_norm(v: Any, default: float = 0.0) -> float:
    """Clamp numeric coordinates/dimensions into the 0..1000 normalized space."""
    try:
        f = float(v)
        return max(0.0, min(1000.0, f))
    except Exception:
        return default


def _parse_json_loose(raw_txt: str) -> dict[str, Any] | None:
    """Extract and parse a JSON object from model output even with markdown fences or extra text."""
    if not raw_txt:
        return None
    s = raw_txt.strip()
    if s.startswith("```"):
        s = re.sub(r"^```(?:json)?\s*", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\s*```$", "", s)
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except Exception:
        match = re.search(r"\{.*\}", s, flags=re.DOTALL)
        if match:
            try:
                obj = json.loads(match.group(0))
                return obj if isinstance(obj, dict) else None
            except Exception:
                return None
    return None


def _extract_gemini_layout(
    image_bytes: bytes,
    mime_type: str,
    api_key: str,
    preferred_model: str = "auto",
) -> tuple[dict[str, Any] | None, str]:
    """Query Gemini Vision to extract editable layout elements with 0..1000 coordinates."""
    prompt = """Extract the worksheet layout into JSON with normalized coordinates (0..1000, top-left=(0,0), bottom-right=(1000,1000)).
Return ONLY valid JSON:
{
  "title": "string",
  "border_stroke_hex": "#0F172A",
  "elements": [
    {
      "el_type": "box|answer_box|line|text|number|image|image_group",
      "x": 0..1000,
      "y": 0..1000,
      "w": 0..1000,
      "h": 0..1000,
      "text": "string",
      "num_val": null,
      "count": 1,
      "font_size": 12.0,
      "bold": false,
      "align": "left|center|right",
      "stroke_hex": "#0F172A",
      "fill_hex": "",
      "dashed": false
    }
  ]
}
Include header labels, outer grid/boxes, math equations/numbers, answer boxes, and any illustrations in back-to-front order."""

    candidate_models = (
        ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-4-hydrogen"]
        if not preferred_model or preferred_model == "auto"
        else [preferred_model, "gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.6-flash"]
    )
    # Deduplicate while preserving order
    seen_models: list[str] = []
    for m_id in candidate_models:
        if m_id and m_id not in seen_models:
            seen_models.append(m_id)

    errors: list[str] = []

    for model_id in seen_models:
        if genai is not None and genai_types is not None:
            try:
                client = genai.Client(api_key=api_key)
                resp = client.models.generate_content(
                    model=model_id,
                    contents=[
                        genai_types.Part.from_bytes(data=image_bytes, mime_type=mime_type or "image/png"),
                        prompt,
                    ],
                    config=genai_types.GenerateContentConfig(
                        response_mime_type="application/json",
                        temperature=0.1,
                    ),
                )
                parsed = _parse_json_loose(getattr(resp, "text", "") or "")
                if isinstance(parsed, dict) and parsed.get("elements"):
                    return parsed, f"OK (google-genai {model_id})"
                errors.append(f"{model_id} [sdk]: empty elements")
            except Exception as exc:
                errors.append(f"{model_id} [sdk]: {str(exc)[:110]}")

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent?key={api_key}"
        payload = {
            "contents": [
                {
                    "parts": [
                        {
                            "inline_data": {
                                "mime_type": mime_type or "image/png",
                                "data": base64.b64encode(image_bytes).decode("utf-8"),
                            }
                        },
                        {"text": prompt},
                    ]
                }
            ],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.1},
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                res_json = json.loads(resp.read().decode("utf-8"))
            cands = res_json.get("candidates") or []
            if not cands:
                errors.append(f"{model_id} [rest]: no candidates")
                continue
            parts = (cands[0].get("content") or {}).get("parts") or []
            txt = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
            parsed = _parse_json_loose(txt)
            if isinstance(parsed, dict) and parsed.get("elements"):
                return parsed, f"OK (REST {model_id})"
            errors.append(f"{model_id} [rest]: JSON parse failed")
        except urllib.error.HTTPError as http_err:
            body_err = ""
            try:
                body_err = http_err.read().decode("utf-8", errors="ignore")[:120]
            except Exception:
                pass
            errors.append(f"{model_id} HTTP {http_err.code}: {body_err or http_err.reason}")
        except Exception as exc:
            errors.append(f"{model_id} [rest]: {str(exc)[:110]}")

    return None, " | ".join(errors[-4:]) if errors else "Unknown error"


def _build_two_col_table_fallback() -> tuple[str, list[CloneElement]]:
    """Build an editable 2-column x 8-row worksheet fallback layout."""
    els: list[CloneElement] = [
        CloneElement(
            el_type="text",
            x=80,
            y=55,
            w=360,
            h=30,
            text="NAME : ___________________",
            font_size=10.5,
            bold=True,
            align="left",
        ),
        CloneElement(
            el_type="text",
            x=540,
            y=55,
            w=380,
            h=30,
            text="DATE : ___________________",
            font_size=10.5,
            bold=True,
            align="left",
        ),
        CloneElement(
            el_type="box",
            x=70,
            y=105,
            w=860,
            h=830,
            stroke_hex="#1E293B",
            fill_hex="#FFFFFF",
        ),
        CloneElement(
            el_type="line",
            x=500,
            y=105,
            w=2,
            h=830,
            stroke_hex="#1E293B",
        ),
    ]
    sample_pairs = [
        ("4 + 5 =", "1 + 5 ="),
        ("3 + 2 =", "4 + 3 ="),
        ("6 + 1 =", "1 + 8 ="),
        ("3 + 0 =", "8 + 2 ="),
        ("1 + 2 =", "9 + 1 ="),
        ("6 + 2 =", "0 + 0 ="),
        ("8 + 2 =", "3 + 6 ="),
        ("2 + 5 =", "4 + 5 ="),
    ]
    row_h = 830.0 / 8.0
    for r_i, (left_eq, right_eq) in enumerate(sample_pairs):
        ry = 105.0 + r_i * row_h
        if r_i > 0:
            els.append(CloneElement(el_type="line", x=70, y=ry, w=860, h=1.5, stroke_hex="#1E293B"))
        els.append(
            CloneElement(
                el_type="text",
                x=90,
                y=ry + 18,
                w=240,
                h=row_h - 36,
                text=left_eq,
                font_size=17.0,
                bold=True,
                align="left",
            )
        )
        els.append(
            CloneElement(
                el_type="answer_box",
                x=350,
                y=ry + 20,
                w=115,
                h=row_h - 40,
                stroke_hex="#1E293B",
                fill_hex="#FFFFFF",
                dashed=False,
            )
        )
        els.append(
            CloneElement(
                el_type="text",
                x=520,
                y=ry + 18,
                w=240,
                h=row_h - 36,
                text=right_eq,
                font_size=17.0,
                bold=True,
                align="left",
            )
        )
        els.append(
            CloneElement(
                el_type="answer_box",
                x=780,
                y=ry + 20,
                w=115,
                h=row_h - 40,
                stroke_hex="#1E293B",
                fill_hex="#FFFFFF",
                dashed=False,
            )
        )

    return "Addition Worksheet", els


def clone_worksheet_exact(
    image_bytes: bytes,
    mime_type: str = "image/png",
    gemini_api_key: str = "",
    preferred_model: str = "auto",
) -> ClonedPageTemplate:
    """Extract editable elements from a sample worksheet image using Gemini with fallback."""
    img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
    w, h = img.size

    parsed = None
    diag_msg = "GEMINI_API_KEY not provided"
    source_lbl = "Local Grid Fallback"

    if gemini_api_key and gemini_api_key.strip():
        parsed, diag_msg = _extract_gemini_layout(
            image_bytes,
            mime_type,
            gemini_api_key.strip(),
            preferred_model=preferred_model,
        )
        if isinstance(parsed, dict) and parsed.get("elements"):
            source_lbl = "Gemini Vision Editable Elements"
        else:
            source_lbl = "Local Grid Fallback (Gemini unavailable)"

    elements: list[CloneElement] = []
    title = "Cloned Worksheet"
    border_hex = "#0F172A"

    if isinstance(parsed, dict) and parsed.get("elements"):
        title = str(parsed.get("title") or "Cloned Worksheet").strip()
        border_hex = str(parsed.get("border_stroke_hex") or "#0F172A").strip()
        for idx_el, raw_el in enumerate(parsed.get("elements", [])):
            if not isinstance(raw_el, dict):
                continue
            el_type = str(raw_el.get("el_type") or "text").strip().lower()
            if el_type not in ("box", "answer_box", "line", "text", "number", "image", "image_group"):
                el_type = "text"
            ex = _clamp_norm(raw_el.get("x"), 50)
            ey = _clamp_norm(raw_el.get("y"), 50)
            ew = max(10.0, _clamp_norm(raw_el.get("w"), 120))
            eh = max(10.0, _clamp_norm(raw_el.get("h"), 35))
            txt = str(raw_el.get("text") or "")
            raw_num = raw_el.get("num_val")
            try:
                n_val = int(raw_num) if raw_num is not None else None
            except Exception:
                n_val = None
            if el_type == "number" and n_val is None and txt.strip().lstrip("-").isdigit():
                n_val = int(txt.strip())
            cnt = max(1, min(25, int(raw_el.get("count") or 1)))
            fsz = max(7.0, min(42.0, float(raw_el.get("font_size") or 12.0)))
            bold = bool(raw_el.get("bold", False))
            align = str(raw_el.get("align") or "center").lower()
            s_hex = str(raw_el.get("stroke_hex") or "#0F172A")
            f_hex = str(raw_el.get("fill_hex") or "")
            dashed = bool(raw_el.get("dashed", el_type == "answer_box"))

            elements.append(
                CloneElement(
                    el_type=el_type,
                    x=ex,
                    y=ey,
                    w=ew,
                    h=eh,
                    text=txt,
                    num_val=n_val,
                    count=cnt,
                    font_size=fsz,
                    bold=bold,
                    align=align,
                    stroke_hex=s_hex,
                    fill_hex=f_hex,
                    dashed=dashed,
                    src=("bear" if (idx_el % 2 == 0) else "cat", None),
                    crop_bytes=None,
                )
            )
    else:
        title, elements = _build_two_col_table_fallback()

    return ClonedPageTemplate(
        width_px=w,
        height_px=h,
        title=title,
        border_stroke_hex=border_hex,
        elements=elements,
        analysis_source=source_lbl,
        diagnostic_msg=diag_msg,
    )


def edit_cloned_element(
    page: ClonedPageTemplate,
    element_index: int,
    new_text: str | None = None,
    new_num_val: int | None = None,
    new_count: int | None = None,
    new_src: tuple[str, str | None] | None = None,
    new_font_size: float | None = None,
    new_x: float | None = None,
    new_y: float | None = None,
    new_w: float | None = None,
    new_h: float | None = None,
    new_el_type: str | None = None,
) -> ClonedPageTemplate:
    """Update text, numeric value, cluster count, font size, type, geometry, or image source."""
    updated = copy.deepcopy(page)
    if element_index < 0 or element_index >= len(updated.elements):
        return updated
    el = updated.elements[element_index]
    el.crop_bytes = None
    if new_el_type is not None:
        t_clean = str(new_el_type).strip().lower()
        if t_clean in ("box", "answer_box", "line", "text", "number", "image", "image_group"):
            el.el_type = t_clean
    if new_x is not None:
        el.x = _clamp_norm(new_x, el.x)
    if new_y is not None:
        el.y = _clamp_norm(new_y, el.y)
    if new_w is not None:
        el.w = max(4.0, _clamp_norm(new_w, el.w))
    if new_h is not None:
        el.h = max(4.0, _clamp_norm(new_h, el.h))
    if new_text is not None:
        el.text = new_text
        if new_num_val is None and new_text.strip().lstrip("-").isdigit():
            el.num_val = int(new_text.strip())
    if new_num_val is not None:
        el.num_val = int(new_num_val)
        el.text = str(int(new_num_val))
    if new_count is not None:
        el.count = max(1, min(25, int(new_count)))
    if new_src is not None:
        el.src = new_src
        if el.el_type not in ("image", "image_group"):
            el.el_type = "image"
    if new_font_size is not None:
        el.font_size = max(7.0, min(42.0, float(new_font_size)))
    return updated


def render_overlay_guide_png(
    orig_image_bytes: bytes,
    page: ClonedPageTemplate,
    selected_idx: int = 0,
) -> bytes:
    """Draw normalized 0..1000 boxes and element numbers over the original image for exact alignment."""
    base = Image.open(io.BytesIO(orig_image_bytes)).convert("RGBA")
    w, h = base.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    for idx, el in enumerate(page.elements):
        x0 = int((el.x / 1000.0) * w)
        y0 = int((el.y / 1000.0) * h)
        x1 = int(((el.x + el.w) / 1000.0) * w)
        y1 = int(((el.y + el.h) / 1000.0) * h)
        is_sel = idx == selected_idx
        outline = (220, 38, 38, 255) if is_sel else (37, 99, 235, 175)
        fill = (220, 38, 38, 36) if is_sel else (37, 99, 235, 14)
        draw.rectangle([x0, y0, x1, y1], outline=outline, fill=fill, width=3 if is_sel else 1)

        tag = f"#{idx + 1}:{el.el_type[:3]}"
        draw.rectangle([x0, max(0, y0 - 16), x0 + max(34, len(tag) * 7), y0], fill=outline)
        draw.text((x0 + 3, max(0, y0 - 14)), tag, fill=(255, 255, 255, 255))

    merged = Image.alpha_composite(base, overlay).convert("RGB")
    out = io.BytesIO()
    merged.save(out, format="PNG")
    return out.getvalue()


def template_to_editable_code(page: ClonedPageTemplate) -> str:
    """Serialize a ClonedPageTemplate into a clean editable JSON code string."""
    payload = {
        "title": page.title,
        "border_stroke_hex": page.border_stroke_hex,
        "elements": [
            {
                "el_type": el.el_type,
                "x": round(float(el.x), 1),
                "y": round(float(el.y), 1),
                "w": round(float(el.w), 1),
                "h": round(float(el.h), 1),
                "text": el.text,
                "num_val": el.num_val,
                "count": int(el.count),
                "font_size": float(el.font_size),
                "bold": bool(el.bold),
                "align": el.align,
                "stroke_hex": el.stroke_hex,
                "fill_hex": el.fill_hex,
                "dashed": bool(el.dashed),
                "image_name": el.src[0] if el.src else "bear",
            }
            for el in page.elements
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def apply_editable_code_to_template(
    base_tpl: ClonedPageTemplate,
    code_str: str,
    image_lookup: dict[str, tuple[str, str | None]],
) -> tuple[ClonedPageTemplate, str]:
    """Parse user-edited JSON code string and update a ClonedPageTemplate safely."""
    parsed = _parse_json_loose(code_str)
    if not isinstance(parsed, dict):
        return copy.deepcopy(base_tpl), "รูปแบบโค้ดไม่ถูกต้อง (ต้องเป็น JSON Object)"

    raw_els = parsed.get("elements")
    if not isinstance(raw_els, list):
        return copy.deepcopy(base_tpl), "ไม่พบรายการ elements ในโค้ด"

    new_tpl = copy.deepcopy(base_tpl)
    if parsed.get("title"):
        new_tpl.title = str(parsed["title"]).strip()
    if parsed.get("border_stroke_hex"):
        new_tpl.border_stroke_hex = str(parsed["border_stroke_hex"]).strip()

    rebuilt: list[CloneElement] = []
    for idx_e, item in enumerate(raw_els):
        if not isinstance(item, dict):
            continue
        el_type = str(item.get("el_type") or "text").strip().lower()
        if el_type not in ("box", "answer_box", "line", "text", "number", "image", "image_group"):
            el_type = "text"

        txt = str(item.get("text") or "")
        raw_num = item.get("num_val")
        try:
            num_v = int(raw_num) if raw_num is not None else None
        except Exception:
            num_v = None
        if num_v is not None and not txt:
            txt = str(num_v)

        img_name = str(item.get("image_name") or "").strip()
        if img_name and img_name in image_lookup:
            chosen_src = image_lookup[img_name]
        elif idx_e < len(base_tpl.elements):
            chosen_src = base_tpl.elements[idx_e].src
        else:
            chosen_src = ("bear", None)

        rebuilt.append(
            CloneElement(
                el_type=el_type,
                x=_clamp_norm(item.get("x"), 50),
                y=_clamp_norm(item.get("y"), 50),
                w=max(8.0, _clamp_norm(item.get("w"), 100)),
                h=max(8.0, _clamp_norm(item.get("h"), 30)),
                text=txt,
                num_val=num_v,
                count=max(1, min(25, int(item.get("count") or 1))),
                font_size=max(7.0, min(42.0, float(item.get("font_size") or 12.0))),
                bold=bool(item.get("bold", False)),
                align=str(item.get("align") or "center").lower(),
                stroke_hex=str(item.get("stroke_hex") or "#0F172A"),
                fill_hex=str(item.get("fill_hex") or ""),
                dashed=bool(item.get("dashed", el_type == "answer_box")),
                src=chosen_src,
                crop_bytes=None,
            )
        )

    new_tpl.elements = rebuilt
    return new_tpl, f"อัปเดตจากโค้ดสำเร็จ ({len(rebuilt)} ชิ้นส่วน)"


def mutate_cloned_pages(
    base_tpl: ClonedPageTemplate,
    categories_map: dict[str, list[Path]],
    selected_categories: list[str] | None,
    total_pages: int = 1,
    seed: int = 2026,
    swap_images: bool = False,
    swap_numbers: bool = False,
    swap_colors: bool = False,
) -> list[ClonedPageTemplate]:
    """Generate 1..100 pages keeping coordinates while randomizing images, numbers, or colors."""
    n_pages = max(1, min(100, int(total_pages)))
    rng = random.Random(int(seed))
    pool = get_pool_for_categories(categories_map, selected_categories)
    out_pages: list[ClonedPageTemplate] = []

    for p_idx in range(n_pages):
        page_copy = copy.deepcopy(base_tpl)
        accent_hex, tint_hex = PALETTES[(p_idx + rng.randint(0, len(PALETTES) - 1)) % len(PALETTES)]
        if swap_colors:
            page_copy.border_stroke_hex = accent_hex

        img_els = [el for el in page_copy.elements if el.el_type in ("image", "image_group")]
        if swap_images and pool:
            new_srcs = [
                (p.stem, str(p))
                for p in rng.choices(pool, k=max(1, len(img_els)))
            ]
        elif swap_images:
            new_srcs = pick_unique_sources(max(1, len(img_els)), rng, [])
        else:
            new_srcs = []

        img_cursor = 0
        for el in page_copy.elements:
            if swap_colors:
                if el.stroke_hex and el.stroke_hex.lower() not in ("#ffffff", ""):
                    el.stroke_hex = accent_hex
                if el.fill_hex and el.fill_hex.lower() not in ("#ffffff", ""):
                    el.fill_hex = tint_hex

            if swap_images and el.el_type in ("image", "image_group"):
                el.crop_bytes = None
                if img_cursor < len(new_srcs):
                    el.src = new_srcs[img_cursor]
                    img_cursor += 1

            if swap_numbers:
                if el.el_type == "number" and el.num_val is not None:
                    new_v = rng.randint(1, max(9, min(20, el.num_val + 4)))
                    el.num_val = new_v
                    el.text = str(new_v)
                elif el.el_type == "image_group" and el.count > 1:
                    el.count = rng.randint(1, min(12, max(5, el.count + 2)))
                elif el.el_type == "text" and any(op in el.text for op in ("+", "-", "=")):
                    def _rep_num(match):
                        """Replace numeric literals with randomized values."""
                        orig = int(match.group(0))
                        return str(rng.randint(1, max(9, min(20, orig + 3))))

                    if "=" in el.text:
                        lhs, rhs = el.text.split("=", 1)
                        lhs_new = re.sub(r"\d+", _rep_num, lhs)
                        el.text = f"{lhs_new}={rhs}"

        out_pages.append(page_copy)

    return out_pages


def _safe_hex(hex_str: str, fallback: str = "#0F172A") -> colors.Color:
    """Safely convert a hex color string to a ReportLab Color instance."""
    try:
        s = (hex_str or "").strip()
        if not s.startswith("#"):
            s = f"#{s}"
        if len(s) in (4, 7):
            return colors.HexColor(s)
    except Exception:
        pass
    return colors.HexColor(fallback)


def render_cloned_pdf(
    pages: list[ClonedPageTemplate],
    font_choice: str = "Auto (Default)",
    custom_font_path: Path | str | None = None,
) -> bytes:
    """Render ClonedPageTemplate pages onto 8.5x11 inch US Letter PDF pages."""
    font_name = register_display_font(font_choice=font_choice, custom_font_path=custom_font_path)
    page_w, page_h = letter
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.setTitle("Cloned Worksheet")

    for page in pages:
        for el in page.elements:
            px = (el.x / 1000.0) * page_w
            pw = (el.w / 1000.0) * page_w
            ph = (el.h / 1000.0) * page_h
            py = page_h - ((el.y + el.h) / 1000.0) * page_h

            c.saveState()
            if el.el_type in ("box", "answer_box"):
                has_fill = bool(el.fill_hex and el.fill_hex.strip())
                c.setStrokeColor(_safe_hex(el.stroke_hex, "#0F172A"))
                if has_fill:
                    c.setFillColor(_safe_hex(el.fill_hex, "#FFFFFF"))
                c.setLineWidth(1.4 if el.el_type == "answer_box" else 1.1)
                if el.dashed:
                    c.setDash([4, 2.5])
                c.roundRect(px, py, pw, ph, radius=4, stroke=1, fill=1 if has_fill else 0)
                c.setDash([])

            elif el.el_type == "line":
                c.setStrokeColor(_safe_hex(el.stroke_hex, "#0F172A"))
                c.setLineWidth(1.1)
                if pw >= ph:
                    mid_y = py + ph / 2.0
                    c.line(px, mid_y, px + pw, mid_y)
                else:
                    mid_x = px + pw / 2.0
                    c.line(mid_x, py, mid_x, py + ph)

            elif el.el_type in ("text", "number"):
                txt = el.text or (str(el.num_val) if el.num_val is not None else "")
                if txt:
                    c.setFillColor(_safe_hex(el.stroke_hex, "#0F172A"))
                    use_font = font_name if el.bold else "Helvetica"
                    c.setFont(use_font, el.font_size)
                    ty = py + ph / 2.0 - el.font_size * 0.34
                    if el.align == "left":
                        c.drawString(px + 2, ty, txt)
                    elif el.align == "right":
                        c.drawRightString(px + pw - 2, ty, txt)
                    else:
                        c.drawCentredString(px + pw / 2.0, ty, txt)

            elif el.el_type in ("image", "image_group"):
                if el.crop_bytes:
                    try:
                        reader = ImageReader(io.BytesIO(el.crop_bytes))
                        c.drawImage(reader, px, py, width=pw, height=ph, mask="auto", preserveAspectRatio=True)
                    except Exception:
                        pass
                else:
                    if el.el_type == "image_group" and el.count > 1:
                        draw_animal_cluster(c, el.src, px, py, pw, ph, el.count)
                    else:
                        draw_animal_image(c, el.src, px, py, pw, ph)

            c.restoreState()

        c.showPage()

    c.save()
    return buf.getvalue()
