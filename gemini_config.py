# gemini_config.py
from __future__ import annotations

import os
from typing import List

# รายชื่อโมเดลมาตรฐาน (เรียงจากตัวหลัก -> ตัวสำรอง)
DEFAULT_GEMINI_MODELS: List[str] = [
    "gemini-2.0-flash",
    "gemini-1.5-flash",
    "gemini-1.5-pro",
]

# โมเดลเก่าที่ถูกแทนที่แล้ว (ใช้สำหรับแปลงชื่ออัตโนมัติถ้ามีค่าค้างใน env/session)
DEPRECATED_MODEL_MAP = {
    "gemini-2.5-flash": "gemini-2.0-flash",
    "gemini-2.5-pro": "gemini-1.5-pro",
    "gemini-2.5": "gemini-2.0-flash",
}


def normalize_gemini_model(model_name: str | None) -> str:
    """แปลงชื่อโมเดลที่ล้าสมัยหรือว่างให้เป็นโมเดลที่ใช้งานได้จริง"""
    if not model_name:
        return DEFAULT_GEMINI_MODELS[0]
    cleaned = model_name.strip()
    if cleaned in DEPRECATED_MODEL_MAP:
        return DEPRECATED_MODEL_MAP[cleaned]
    if "2.5" in cleaned:
        return "gemini-2.0-flash"
    return cleaned


def get_primary_model() -> str:
    """ดึงโมเดลหลักจาก Environment Variable หรือใช้ค่าเริ่มต้น"""
    env_model = os.getenv("GEMINI_MODEL", "").strip()
    return normalize_gemini_model(env_model) if env_model else DEFAULT_GEMINI_MODELS[0]


def get_model_candidates(preferred: str | None = None) -> List[str]:
    """คืนรายการโมเดลสำหรับทำ Fallback โดยไม่ซ้ำกัน"""
    ordered = []
    if preferred:
        ordered.append(normalize_gemini_model(preferred))
    ordered.append(get_primary_model())
    ordered.extend(DEFAULT_GEMINI_MODELS)

    seen = set()
    result = []
    for m in ordered:
        if m and m not in seen:
            seen.add(m)
            result.append(m)
    return result
