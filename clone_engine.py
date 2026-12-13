import base64
import copy
import io
import json
import random
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from worksheet_generator import (
    PALETTES,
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
    el_type: str  # "box", "answer_box", "line", "text", "number", "image", "image_group"
    x: float      # 0..1000 (normalized left)
    y: float      # 0..1000 (normalized top)
    w: float      # 0..1000 (normalized width)
    h: float      # 0..1000 (normalized height)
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
    crop_bytes: bytes | None = None  # ภาพครอปจากต้นฉบับสำหรับโหมดเหมือน 100%


@dataclass
class ClonedPageTemplate:
    width_px: int
    height_px: int
    title: str
    border_stroke_hex: str
    elements: list[CloneElement] = field(default_factory=list)
    analysis_source: str = "Local Fallback"


def _clamp_norm(v: Any, default: float = 0.0) -> float:
    try:
        f = float(v)
        return max(0.0, min(1000.0, f))
    except Exception:
        return default


def _crop_normalized_region(img: Image.Image, x: float, y: float, w: float, h: float) -> bytes:
    iw, ih = img.size
    left = max(0, min(iw - 2, int(round((x / 1000.0) * iw))))
    top = max(0, min(ih - 2, int(round((y / 1000.0) * ih))))
    right = max(left + 2, min(iw, int(round(((x + w) / 1000.0) * iw))))
    bottom = max(top + 2, min(ih, int(round(((y + h) / 1000.0) * ih))))
    cropped = img.crop((left, top, right, bottom))
    buf = io.BytesIO()
    cropped.save(buf, format="PNG")
    return buf.getvalue()


def _extract_gemini_layout(image_bytes: bytes, mime_type: str, api_key: str) -> dict[str, Any] | None:
    prompt = """You are a precision document layout extractor. Deconstruct this worksheet image into exact normalized coordinates (0 to 1000, where (0,0) is top-left and (1000,1000) is bottom-right) so it can be reconstructed 100% identically.

Return ONLY valid JSON (no markdown) with this schema:
{
  "title": "main worksheet title text",
  "border_stroke_hex": "#1E293B",
  "elements": [
    {
      "el_type": one of ["box", "answer_box", "line", "text", "number", "image", "image_group"],
      "x": number 0..1000,
      "y": number 0..1000,
      "w": number 0..1000,
      "h": number 0..1000,
      "text": "exact text string if el_type is text or number",
      "num_val": integer if numeric value, else null,
      "count": integer count of objects if image or image_group (default 1),
      "font_size": estimated point size 8..28,
      "bold": true or false,
      "align": "left" or "center" or "right",
      "stroke_hex": "#0F172A",
      "fill_hex": "#FFFFFF" or "" if transparent,
      "dashed": true or false
    }
  ]
}

Rules:
1. Extract EVERY visible container box, dashed answer box, divider line, header banner, title, instruction text, problem number, math equation/symbol, and EVERY illustration/picture area with its exact bounding box (x, y, w, h).
2. Order elements from back-to-front (outer containers/boxes first, then lines, then text/numbers/images inside them).
3. Keep exact text wording and numbers from the original image."""

    if genai is not None and genai_types is not None:
        try:
            client = genai.Client(api_key=api_key)
            resp = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=[
                    genai_types.Part.from_bytes(data=image_bytes, mime_type=mime_type or "image/png"),
                    prompt,
                ],
                config=genai_types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.1,
                ),
            )
            txt = (resp.text or "").strip()
            if txt:
                return json.loads(txt)
        except Exception:
            pass

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={api_key}"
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
    with urllib.request.urlopen(req, timeout=35) as resp:
        res_json = json.loads(resp.read().decode("utf-8"))
    cands = res_json.get("candidates") or []
    if not cands:
        return None
    parts = (cands[0].get("content") or {}).get("parts") or []
    txt = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
    if txt.startswith("```"):
        txt = txt.strip("`")
        if txt.startswith("json"):
            txt = txt[4:].strip()
    return json.loads(txt) if txt else None


def clone_worksheet_exact(
    image_bytes: bytes,
    mime_type: str = "image/png",
    gemini_api_key: str = "",
) -> ClonedPageTemplate:
    """ขั้นที่ 1: ถอดพิกัดและแยกองค์ประกอบ (ข้อความ ตัวเลข กล่อง ภาพ) เป็นชิ้นส่วนที่แก้ไขได้จริง"""
    img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
    w, h = img.size

    parsed = None
    source_lbl = "Local Fallback (ใส่ GEMINI_API_KEY เพื่อแยกชิ้นส่วนอัตโนมัติ)"
    if gemini_api_key and gemini_api_key.strip():
        try:
            parsed = _extract_gemini_layout(image_bytes, mime_type, gemini_api_key.strip())
            if isinstance(parsed, dict) and parsed.get("elements"):
                source_lbl = "Gemini Vision Editable Elements"
        except Exception:
            parsed = None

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
            ew = max(12.0, _clamp_norm(raw_el.get("w"), 120))
            eh = max(12.0, _clamp_norm(raw_el.get("h"), 40))
            txt = str(raw_el.get("text") or "")
            n_val = raw_el.get("num_val")
            try:
                n_val = int(n_val) if n_val is not None else None
            except Exception:
                n_val = None
            if el_type == "number" and n_val is None and txt.strip().isdigit():
                n_val = int(txt.strip())
            cnt = max(1, min(25, int(raw_el.get("count") or 1)))
            fsz = max(7.0, min(36.0, float(raw_el.get("font_size") or 12.0)))
            bold = bool(raw_el.get("bold", False))
            align = str(raw_el.get("align") or "center").lower()
            s_hex = str(raw_el.get("stroke_hex") or "#0F172A")
            f_hex = str(raw_el.get("fill_hex") or "")
            dashed = bool(raw_el.get("dashed", el_type == "answer_box"))

            # ไม่ฝัง crop_bytes ภาพต้นฉบับเพื่อให้สามารถเปลี่ยน/แก้ไขภาพและองค์ประกอบได้อิสระ 100%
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
        # กรณีไม่มี API Key หรือวิเคราะห์ไม่สำเร็จ: สร้างโครงกล่องโจทย์ + ข้อความ + ช่องคำตอบที่แก้ไขได้จริงแทนการแปะภาพ
        title = "Editable Worksheet Template"
        elements.append(
            CloneElement(
                el_type="box",
                x=50,
                y=40,
                w=900,
                h=80,
                stroke_hex="#0F172A",
                fill_hex="#EFF6FF",
            )
        )
        elements.append(
            CloneElement(
                el_type="text",
                x=80,
                y=55,
                w=840,
                h=50,
                text="Math Practice Worksheet",
                font_size=18.0,
                bold=True,
                align="center",
                stroke_hex="#0F172A",
            )
        )
        for r_i in range(2):
            for c_i in range(3):
                q_idx = r_i * 3 + c_i + 1
                bx = 50 + c_i * 310
                by = 160 + r_i * 380
                elements.append(
                    CloneElement(
                        el_type="box",
                        x=bx,
                        y=by,
                        w=280,
                        h=340,
                        stroke_hex="#1E3A8A",
                        fill_hex="#FFFFFF",
                    )
                )
                elements.append(
                    CloneElement(
                        el_type="number",
                        x=bx + 15,
                        y=by + 12,
                        w=40,
                        h=30,
                        text=str(q_idx),
                        num_val=q_idx,
                        font_size=12.0,
                        bold=True,
                        align="left",
                        stroke_hex="#1E3A8A",
                    )
                )
                elements.append(
                    CloneElement(
                        el_type="image_group",
                        x=bx + 30,
                        y=by + 50,
                        w=220,
                        h=180,
                        count=q_idx + 1,
                        src=("bear", None),
                    )
                )
                elements.append(
                    CloneElement(
                        el_type="answer_box",
                        x=bx + 90,
                        y=by + 255,
                        w=100,
                        h=55,
                        stroke_hex="#1E3A8A",
                        fill_hex="#FFFFFF",
                        dashed=True,
                    )
                )
                elements.append(
                    CloneElement(
                        el_type="number",
                        x=bx + 95,
                        y=by + 262,
                        w=90,
                        h=40,
                        text="",
                        num_val=None,
                        font_size=16.0,
                        bold=True,
                        align="center",
                        stroke_hex="#0F172A",
                    )
                )

    return ClonedPageTemplate(
        width_px=w,
        height_px=h,
        title=title,
        border_stroke_hex=border_hex,
        elements=elements,
        analysis_source=source_lbl,
    )


def edit_cloned_element(
    page: ClonedPageTemplate,
    element_index: int,
    new_text: str | None = None,
    new_num_val: int | None = None,
    new_count: int | None = None,
    new_src: tuple[str, str | None] | None = None,
    new_font_size: float | None = None,
) -> ClonedPageTemplate:
    """แก้ไของค์ประกอบเฉพาะชิ้น (ข้อความ ตัวเลข จำนวนรูป หรือรูปภาพ) แบบทันที"""
    updated = copy.deepcopy(page)
    if element_index < 0 or element_index >= len(updated.elements):
        return updated
    el = updated.elements[element_index]
    el.crop_bytes = None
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
    """ขั้นที่ 2: คงพิกัดตำแหน่งต้นฉบับ 100% แล้วเลือกสลับรูปภาพ / ตัวเลข / สี ทีหลังได้"""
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
        new_srcs = pick_unique_sources(max(1, len(img_els)), rng, pool) if swap_images else []

        img_cursor = 0
        for el in page_copy.elements:
            if swap_colors:
                if el.stroke_hex and el.stroke_hex.lower() not in ("#ffffff", ""):
                    el.stroke_hex = accent_hex
                if el.fill_hex and el.fill_hex.lower() not in ("#ffffff", ""):
                    el.fill_hex = tint_hex

            if swap_images and el.el_type in ("image", "image_group"):
                el.crop_bytes = None  # ล้างภาพครอปต้นฉบับเพื่อวาดภาพใหม่จากคลัง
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
                    import re

                    def _rep_num(m):
                        orig = int(m.group(0))
                        return str(rng.randint(1, max(9, min(20, orig + 3))))

                    # สุ่มตัวเลขฝั่งซ้ายของเครื่องหมาย = เพื่อไม่ให้โจทย์ผิด
                    if "=" in el.text:
                        lhs, rhs = el.text.split("=", 1)
                        lhs_new = re.sub(r"\d+", _rep_num, lhs)
                        el.text = f"{lhs_new}={rhs}"

        out_pages.append(page_copy)

    return out_pages


def _safe_hex(hex_str: str, fallback: str = "#0F172A") -> colors.Color:
    try:
        s = hex_str.strip()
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
    """เรนเดอร์ ClonedPageTemplate เป็นไฟล์ PDF ขนาด 8.5x11 นิ้วตามพิกัดจริง"""
    from reportlab.lib.utils import ImageReader

    font_name = register_display_font(font_choice=font_choice, custom_font_path=custom_font_path)
    page_w, page_h = letter
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.setTitle("Cloned Worksheet")

    for page in pages:
        c.saveState()
        c.setStrokeColor(_safe_hex(page.border_stroke_hex, "#0F172A"))
        c.setLineWidth(1.5)
        c.rect(14, 14, page_w - 28, page_h - 28, stroke=1, fill=0)
        c.restoreState()

        for el in page.elements:
            px = (el.x / 1000.0) * page_w
            pw = (el.w / 1000.0) * page_w
            ph = (el.h / 1000.0) * page_h
            # ReportLab วัด y จากด้านล่างขึ้นบน
            py = page_h - ((el.y + el.h) / 1000.0) * page_h

            c.saveState()
            if el.el_type in ("box", "answer_box"):
                has_fill = bool(el.fill_hex and el.fill_hex.strip())
                c.setStrokeColor(_safe_hex(el.stroke_hex, "#0F172A"))
                if has_fill:
                    c.setFillColor(_safe_hex(el.fill_hex, "#FFFFFF"))
                c.setLineWidth(1.6 if el.el_type == "answer_box" else 1.2)
                if el.dashed or el.el_type == "answer_box":
                    c.setDash([4, 2.5])
                c.roundRect(px, py, pw, ph, radius=5, stroke=1, fill=1 if has_fill else 0)
                c.setDash([])

            elif el.el_type == "line":
                c.setStrokeColor(_safe_hex(el.stroke_hex, "#0F172A"))
                c.setLineWidth(1.2)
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
                        from worksheet_generator import draw_animal_cluster

                        draw_animal_cluster(c, el.src, px, py, pw, ph, el.count)
                    else:
                        draw_animal_image(c, el.src, px, py, pw, ph)

            c.restoreState()

        c.showPage()

    c.save()
    return buf.getvalue()
