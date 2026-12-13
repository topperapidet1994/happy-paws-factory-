import io
import re
from dataclasses import dataclass
from PIL import Image, ImageStat

try:
    import pytesseract
except Exception:
    pytesseract = None


@dataclass
class ReferenceLayoutSpec:
    width_px: int
    height_px: int
    aspect_ratio: float
    suggested_rows: int
    suggested_cols: int
    answer_zone: str  # "right", "bottom", or "center"
    dominant_rgb: tuple[int, int, int]
    suggested_accent_hex: str
    suggested_tint_hex: str
    detected_topic_key: str = "kindergarten_t01"
    detected_topic_label: str = "Counting & Cardinality (1–10)"
    detected_grade_level: str = "Kindergarten (Ages 5-6)"
    detected_difficulty: str = "Medium"
    detected_text: str = ""


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = [max(0, min(255, int(v))) for v in rgb]
    return f"#{r:02X}{g:02X}{b:02X}"


def _tint_from_rgb(rgb: tuple[int, int, int]) -> str:
    r, g, b = [int(v + (255 - v) * 0.86) for v in rgb[:3]]
    return _rgb_to_hex((r, g, b))


def _infer_topic_from_text_and_shape(
    text: str,
    ratio: float,
    rows: int,
    cols: int,
) -> tuple[str, str, str, str]:
    """วิเคราะห์เรื่อง/หัวข้อ ระดับชั้น และความยากจากข้อความในภาพและโครงกริด"""
    t = (text or "").lower()

    # ตรวจจับระดับชั้นจากข้อความถ้ามี
    grade = "Kindergarten (Ages 5-6)"
    if any(k in t for k in ["pre-k", "prek", "pre k", "ages 3-4"]):
        grade = "Pre-K (Ages 3-4)"
    elif any(k in t for k in ["grade 3", "3rd grade"]):
        grade = "Grade 3 (Ages 8-9)"
    elif any(k in t for k in ["grade 2", "2nd grade"]):
        grade = "Grade 2 (Ages 7-8)"
    elif any(k in t for k in ["grade 1", "1st grade"]):
        grade = "Grade 1 (Ages 6-7)"

    # ตรวจจับความยากคร่าวๆ
    diff = "Medium"
    if any(k in t for k in ["easy", "pre-k", "1-5"]):
        diff = "Easy"
    elif any(k in t for k in ["challenge", "hard", "multiply", "multiplication", "two-step"]):
        diff = "Challenge"

    # ตรวจจับประเภทโจทย์ (จับคู่กับ key ใน GRADE_TOPICS ของ Kindergarten เป็นหลัก)
    if any(k in t for k in ["pattern", "comes next", "circle a", "circle b", "ab pattern", "abb"]):
        return ("kindergarten_t08", "Picture Patterns (A, B, C)", grade, diff)
    if any(k in t for k in ["value key", "picture value", "value grid"]):
        return ("kindergarten_t09", "Picture Value Grid", grade, diff)
    if any(k in t for k in ["match", "draw a line"]):
        return ("kindergarten_t03", "Match Pictures to Numbers", grade, diff)
    if any(k in t for k in [">", "<", "compare", "greater", "less", "more or less", "fewer"]):
        if "greater" in t or "more" in t:
            return ("kindergarten_t04", "Greater Number Box", grade, diff)
        if "less" in t or "fewer" in t:
            return ("kindergarten_t05", "Less Number Box", grade, diff)
        return ("kindergarten_t02", "Comparing Groups (>, <, =)", grade, diff)
    if "-" in t or any(k in t for k in ["subtract", "subtraction", "take away", "minus", "left"]):
        return ("kindergarten_t07", "Subtraction from 10", grade, diff)
    if "+" in t or any(k in t for k in ["add", "addition", "sum", "plus", "make 10"]):
        return ("kindergarten_t06", "Addition to 10", grade, diff)

    # หากอ่านข้อความไม่ได้หรือไม่มีคีย์เวิร์ด ให้เดาจากสัดส่วน/กริด
    if rows >= 5 and cols == 1:
        return ("kindergarten_t02", "Comparing Groups (>, <, =)", grade, diff)
    if ratio > 1.25:
        return ("kindergarten_t06", "Addition to 10", grade, diff)

    return ("kindergarten_t01", "Counting & Cardinality (1–10)", grade, diff)


def analyze_reference_image(image_bytes: bytes) -> ReferenceLayoutSpec:
    """วิเคราะห์สัดส่วน โครงโซน แถว/คอลัมน์ โทนสี และเรื่องของโจทย์จากภาพตัวอย่าง"""
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    w, h = img.size
    ratio = w / max(1, h)

    stat = ImageStat.Stat(img)
    mean_rgb = tuple(int(v) for v in stat.mean[:3])

    best_rgb = mean_rgb
    best_sat = -1.0
    thumb = img.resize((80, 80))
    for px_r, px_g, px_b in thumb.getdata():
        mx = max(px_r, px_g, px_b)
        mn = min(px_r, px_g, px_b)
        sat = mx - mn
        if sat > best_sat and 25 < mx < 245:
            best_sat = sat
            best_rgb = (int(px_r * 0.72), int(px_g * 0.72), int(px_b * 0.72))

    accent_hex = _rgb_to_hex(best_rgb) if best_sat >= 20 else "#1E3A8A"
    tint_hex = _tint_from_rgb(best_rgb) if best_sat >= 20 else "#EFF6FF"

    if ratio > 1.15:
        suggested_rows, suggested_cols = 2, 3
        answer_zone = "right"
    elif ratio < 0.72:
        suggested_rows, suggested_cols = 4, 2
        answer_zone = "bottom"
    else:
        suggested_rows, suggested_cols = 3, 2
        answer_zone = "right"

    ocr_text = ""
    if pytesseract is not None:
        try:
            # ขยายภาพเล็กน้อยช่วยให้ OCR อ่านตัวเลข/สัญลักษณ์ได้ดีขึ้น
            up = img.resize((min(1800, w * 2), min(2400, h * 2)))
            ocr_text = pytesseract.image_to_string(up) or ""
            ocr_text = re.sub(r"\s+", " ", ocr_text).strip()
        except Exception:
            ocr_text = ""

    topic_key, topic_label, grade_lvl, diff_lvl = _infer_topic_from_text_and_shape(
        ocr_text, ratio, suggested_rows, suggested_cols
    )

    return ReferenceLayoutSpec(
        width_px=w,
        height_px=h,
        aspect_ratio=round(ratio, 3),
        suggested_rows=suggested_rows,
        suggested_cols=suggested_cols,
        answer_zone=answer_zone,
        dominant_rgb=mean_rgb,
        suggested_accent_hex=accent_hex,
        suggested_tint_hex=tint_hex,
        detected_topic_key=topic_key,
        detected_topic_label=topic_label,
        detected_grade_level=grade_lvl,
        detected_difficulty=diff_lvl,
        detected_text=ocr_text[:300],
    )
