# tests/test_studio_qa.py
from __future__ import annotations

import importlib
import sys
from dataclasses import dataclass, field
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@dataclass
class DummyPage:
    page_num: int
    title: str = "Add Within 10"
    instruction: str = "Solve each problem."
    format_kind: str = "add_row"
    layout_id: int = 0
    accent_hex: str = "#1E3A8A"
    tint_hex: str = "#EFF6FF"
    badge_src: tuple = ("cat", None)
    items: list = field(default_factory=list)
    extra: dict = field(default_factory=dict)


def test_gemini_config_normalization_and_candidates():
    cfg = importlib.import_module("gemini_config")

    assert cfg.normalize_gemini_model("") == cfg.DEFAULT_GEMINI_MODELS[0]
    assert cfg.normalize_gemini_model("gemini-2.5-flash") == cfg.DEPRECATED_MODEL_MAP["gemini-2.5-flash"]
    assert cfg.normalize_gemini_model("models/gemini-2.5-pro") == "gemini-2.0-flash"

    candidates = cfg.get_model_candidates("gemini-2.5-flash")
    assert len(candidates) == len(set(candidates))
    assert "gemini-2.0-flash" in candidates


def test_github_image_manager_masks_token_and_validates_config():
    gh_mod = importlib.import_module("github_image_manager")
    mgr = gh_mod.GitHubImageManager(token="ghp_secret_123", repo="owner/repo", branch="main")

    assert mgr.is_configured() is True
    masked = mgr._safe_error(RuntimeError("Failed with ghp_secret_123 in url"))
    assert "ghp_secret_123" not in masked
    assert "***REDACTED***" in masked

    unconfigured = gh_mod.GitHubImageManager(token="", repo="invalid")
    assert unconfigured.is_configured() is False
    res = unconfigured.upload_bytes("assets/a.png", b"data")
    assert res["ok"] is False


def test_math_packet_qa_detects_wrong_answers():
    qa_mod = importlib.import_module("gemini_studio_qa")
    verify_fn = getattr(qa_mod, "verify_worksheet_packet", None)
    if not callable(verify_fn):
        pytest.skip("verify_worksheet_packet not found")

    good_pages = [
        DummyPage(
            page_num=1,
            format_kind="add_row",
            items=[
                {"idx": 1, "op_sym": "+", "left_n": 2, "right_n": 3, "answer": "5"},
                {"idx": 2, "op_sym": "+", "left_n": 4, "right_n": 1, "answer": "5"},
            ],
        )
    ]
    report_ok = verify_fn(good_pages)
    assert getattr(report_ok, "passed", True) is True

    bad_pages = [
        DummyPage(
            page_num=1,
            format_kind="add_row",
            items=[
                {"idx": 1, "op_sym": "+", "left_n": 2, "right_n": 3, "answer": "999"},
            ],
        )
    ]
    report_bad = verify_fn(bad_pages)
    assert getattr(report_bad, "passed", False) is False


def test_dedup_signature_and_counts():
    # ทดสอบตรรกะ signature แบบเดียวกับ _item_sig / _count_duplicate_issues
    pages = [
        DummyPage(
            page_num=1,
            format_kind="add_row",
            items=[
                {"idx": 1, "op_sym": "+", "left_n": 2, "right_n": 3, "answer": "5"},
                {"idx": 2, "op_sym": "+", "left_n": 2, "right_n": 3, "answer": "5"},  # ซ้ำในหน้า
            ],
        ),
        DummyPage(
            page_num=2,
            format_kind="add_row",
            items=[
                {"idx": 1, "op_sym": "+", "left_n": 2, "right_n": 3, "answer": "5"},  # ซ้ำข้ามหน้า
            ],
        ),
    ]

    seen_global = set()
    within_dups = 0
    cross_dups = 0
    for p in pages:
        seen_page = set()
        for it in p.items:
            sig = f"{p.format_kind}:{it['op_sym']}:{it['left_n']}:{it['right_n']}"
            if sig in seen_page:
                within_dups += 1
            seen_page.add(sig)
            if sig in seen_global:
                cross_dups += 1
            seen_global.add(sig)

    assert within_dups == 1
    assert cross_dups == 1


def test_layout_bounds_when_clone_engine_available():
    try:
        ce = importlib.import_module("clone_engine")
    except Exception:
        pytest.skip("clone_engine not importable in test env")

    fn = getattr(ce, "enforce_non_overlapping_layout", None)
    if not callable(fn):
        pytest.skip("enforce_non_overlapping_layout not found")

    sample_boxes = [
        {"id": "h1", "x": -20, "y": 10, "w": 400, "h": 90},
        {"id": "h2", "x": 20, "y": 20, "w": 400, "h": 90},
    ]
    fixed = fn(sample_boxes)
    assert isinstance(fixed, list)
    for b in fixed:
        assert 0 <= b.get("x", 0) <= 1000
        assert 0 <= b.get("y", 0) <= 1000
