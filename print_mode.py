# print_mode.py
from __future__ import annotations

import copy
import io
from typing import Any, List, Tuple

from PIL import Image, ImageOps

PRINT_MODE_COLOR = "Color"
PRINT_MODE_BW_LINE_ART = "B&W Print-Friendly (Line Art)"
PRINT_MODES: List[str] = [PRINT_MODE_COLOR, PRINT_MODE_BW_LINE_ART]


def is_bw_mode(mode: str | None) -> bool:
    return (mode or "").strip() == PRINT_MODE_BW_LINE_ART


def image_bytes_to_bw_line_art(
    raw_bytes: bytes,
    threshold: int = 205,
    output_format: str = "PNG",
) -> bytes:
    """แปลงรูปภาพเป็นขาว-ดำคมชัดสำหรับประหยัดหมึกพิมพ์ใบงาน"""
    if not raw_bytes:
        return b""
    try:
        with Image.open(io.BytesIO(bytes(raw_bytes))) as im:
            rgba = im.convert("RGBA")
            white_bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            composited = Image.alpha_composite(white_bg, rgba)
            gray = ImageOps.grayscale(composited.convert("RGB"))
            # เพิ่มคอนทราสต์เล็กน้อยให้เส้นขอบชัดก่อนทำ threshold
            autocontrast = ImageOps.autocontrast(gray, cutoff=2)
            bw = autocontrast.point(lambda p: 255 if p >= threshold else 0, mode="1")
            out = io.BytesIO()
            bw.convert("L").save(out, format=output_format)
            return out.getvalue()
    except Exception:
        return bytes(raw_bytes)


def apply_print_mode_to_pages(pages: List[Any], mode: str) -> List[Any]:
    """คืนสำเนาหน้าใบงานที่ปรับโทนสี/กรอบสำหรับโหมดพิมพ์ B&W โดยไม่ทำลาย state ต้นฉบับ"""
    cloned = copy.deepcopy(pages or [])
    if not is_bw_mode(mode):
        return cloned

    for pg in cloned:
        try:
            pg.accent_hex = "#111827"
        except Exception:
            pass
        try:
            pg.tint_hex = "#FFFFFF"
        except Exception:
            pass
        extra = getattr(pg, "extra", None)
        if isinstance(extra, dict):
            extra["print_mode"] = PRINT_MODE_BW_LINE_ART
            extra["bw_line_art"] = True
        else:
            try:
                pg.extra = {"print_mode": PRINT_MODE_BW_LINE_ART, "bw_line_art": True}
            except Exception:
                pass
    return cloned


def apply_print_mode_to_preview_pngs(
    preview_pngs: List[Tuple[int, bytes]],
    mode: str,
    threshold: int = 215,
) -> List[Tuple[int, bytes]]:
    """แปลงภาพพรีวิวหน้าใบงานเป็น B&W เมื่อเลือกโหมด Print-Friendly"""
    if not is_bw_mode(mode):
        return list(preview_pngs or [])
    return [
        (pg_num, image_bytes_to_bw_line_art(png_b, threshold=threshold, output_format="PNG"))
        for pg_num, png_b in (preview_pngs or [])
    ]
