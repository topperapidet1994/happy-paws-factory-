import io
from dataclasses import dataclass
from PIL import Image, ImageStat


@dataclass
class ReferenceLayoutSpec:
    width_px: int
    height_px: int
    aspect_ratio: float
    suggested_rows: int
    suggested_cols: int
    answer_zone: str  # "right", "bottom", or "center"
    dominant_rgb: tuple[int, int, int]


def analyze_reference_image(image_bytes: bytes) -> ReferenceLayoutSpec:
    """วิเคราะห์สัดส่วน โครงโซน และโทนสีเบื้องต้นจากภาพตัวอย่างที่อัปโหลด"""
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    w, h = img.size
    ratio = w / max(1, h)

    # ประเมินโทนสีเฉลี่ยส่วนขอบ/หัวกระดาษเพื่อนำไปจับคู่กรอบ
    stat = ImageStat.Stat(img)
    mean_rgb = tuple(int(v) for v in stat.mean[:3])

    # ประเมินจำนวนแถว/คอลัมน์คร่าวๆ จากสัดส่วนภาพตัวอย่าง
    if ratio > 1.15:
        suggested_rows, suggested_cols = 2, 3
        answer_zone = "right"
    elif ratio < 0.72:
        suggested_rows, suggested_cols = 4, 2
        answer_zone = "bottom"
    else:
        suggested_rows, suggested_cols = 3, 2
        answer_zone = "right"

    return ReferenceLayoutSpec(
        width_px=w,
        height_px=h,
        aspect_ratio=round(ratio, 3),
        suggested_rows=suggested_rows,
        suggested_cols=suggested_cols,
        answer_zone=answer_zone,
        dominant_rgb=mean_rgb,
    )
