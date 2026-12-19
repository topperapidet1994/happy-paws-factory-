# github_sync_store.py
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from github_image_manager import GitHubImageManager


def _slugify(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", (name or "").strip()).strip("_")
    return slug or "general"


def sync_logo_to_github(
    mgr: Optional[GitHubImageManager],
    logo_bytes: bytes,
    folder: str = "assets/brand",
    filename: str = "active_logo.png",
) -> Dict[str, Any]:
    """อัปโหลดโลโก้ร้านขึ้น GitHub Repo แบบถาวร"""
    if mgr is None or not mgr.is_configured():
        return {"ok": False, "error": "GitHub manager ยังไม่ได้ตั้งค่า"}
    if not logo_bytes:
        return {"ok": False, "error": "ไม่มีข้อมูลโลโก้"}

    clean_folder = folder.strip("/")
    clean_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("_") or "active_logo.png"
    path = f"{clean_folder}/{clean_name}" if clean_folder else clean_name
    return mgr.upload_bytes(
        path=path,
        content=bytes(logo_bytes),
        commit_message=f"Sync Happy Paws brand logo: {clean_name}",
    )


def delete_logo_from_github(
    mgr: Optional[GitHubImageManager],
    folder: str = "assets/brand",
    filename: str = "active_logo.png",
) -> Dict[str, Any]:
    """ลบโลโก้ร้านบน GitHub Repo"""
    if mgr is None or not mgr.is_configured():
        return {"ok": False, "error": "GitHub manager ยังไม่ได้ตั้งค่า"}
    clean_folder = folder.strip("/")
    path = f"{clean_folder}/{filename}" if clean_folder else filename
    return mgr.delete_file(path=path, commit_message="Remove Happy Paws brand logo")


def sync_category_files_to_github(
    mgr: Optional[GitHubImageManager],
    category_name: str,
    files: List[tuple[str, bytes]],
    base_folder: str = "assets/categories",
) -> Dict[str, Any]:
    """อัปโหลดไฟล์รูปในหมวดหมู่ขึ้น GitHub แล้วอัปเดต manifest.json ของหมวดนั้น"""
    if mgr is None or not mgr.is_configured():
        return {"ok": False, "error": "GitHub manager ยังไม่ได้ตั้งค่า", "uploaded": []}

    cat_slug = _slugify(category_name)
    cat_dir = f"{base_folder.strip('/')}/{cat_slug}" if base_folder.strip("/") else cat_slug

    uploaded_paths: List[str] = []
    errors: List[str] = []

    for orig_name, raw in files:
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", orig_name).strip("_") or "img.png"
        path = f"{cat_dir}/{safe_name}"
        res = mgr.upload_bytes(
            path=path,
            content=bytes(raw),
            commit_message=f"Sync category '{category_name}' image: {safe_name}",
        )
        if res.get("ok"):
            uploaded_paths.append(path)
        else:
            errors.append(f"{safe_name}: {res.get('error', 'upload failed')}")

    existing_files = mgr.list_files(cat_dir, extensions=(".png", ".jpg", ".jpeg", ".webp"))
    manifest = {
        "category_name": category_name,
        "slug": cat_slug,
        "folder": cat_dir,
        "files": sorted({item["name"] for item in existing_files if item.get("name")}),
    }
    manifest_path = f"{cat_dir}/manifest.json"
    man_res = mgr.upload_bytes(
        path=manifest_path,
        content=json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8"),
        commit_message=f"Update manifest for category '{category_name}'",
    )

    return {
        "ok": len(errors) == 0 and bool(man_res.get("ok")),
        "category_name": category_name,
        "folder": cat_dir,
        "uploaded": uploaded_paths,
        "manifest_path": manifest_path,
        "errors": errors,
    }


def load_remote_categories_manifest(
    mgr: Optional[GitHubImageManager],
    base_folder: str = "assets/categories",
) -> Dict[str, Dict[str, Any]]:
    """อ่านรายชื่อไฟล์/หมวดหมู่จาก GitHub Repo เพื่อใช้ตรวจสอบว่าหมวดไหนถูกซิงก์ไว้แล้ว"""
    if mgr is None or not mgr.is_configured():
        return {}

    root_files = mgr.list_files(base_folder.strip("/"))
    out: Dict[str, Dict[str, Any]] = {}
    for item in root_files:
        if item.get("name") == "manifest.json" and item.get("download_url"):
            import requests

            try:
                resp = requests.get(item["download_url"], timeout=15)
                if resp.status_code == 200:
                    data = resp.json()
                    cname = str(data.get("category_name") or item["path"])
                    out[cname] = data
            except Exception:
                continue
    return out


def download_category_to_local_dir(
    mgr: Optional[GitHubImageManager],
    category_name: str,
    local_root: Path,
    base_folder: str = "assets/categories",
) -> int:
    """ดึงรูปภาพของหมวดหมู่จาก GitHub ลงโฟลเดอร์แคชในเครื่อง (เช่นหลัง redeploy)"""
    if mgr is None or not mgr.is_configured():
        return 0

    import requests

    cat_slug = _slugify(category_name)
    cat_dir = f"{base_folder.strip('/')}/{cat_slug}" if base_folder.strip("/") else cat_slug
    remote_imgs = mgr.list_files(cat_dir, extensions=(".png", ".jpg", ".jpeg", ".webp"))
    if not remote_imgs:
        return 0

    target_dir = Path(local_root) / f"cat_{cat_slug}"
    target_dir.mkdir(parents=True, exist_ok=True)
    saved = 0
    for item in remote_imgs:
        url = item.get("download_url")
        name = item.get("name")
        if not url or not name:
            continue
        try:
            resp = requests.get(url, timeout=20)
            if resp.status_code == 200 and len(resp.content) > 50:
                (target_dir / name).write_bytes(resp.content)
                saved += 1
        except Exception:
            continue
    return saved
