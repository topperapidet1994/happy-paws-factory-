# github_image_manager.py
from __future__ import annotations

import base64
from typing import Any, Dict, List, Optional
import requests


class GitHubImageManager:
    """ตัวจัดการอัปโหลด/ดึง/ลบไฟล์รูปภาพและ assets บน GitHub Repo (จุดเดียวของโปรเจกต์)"""

    API_BASE = "https://api.github.com"

    def __init__(
        self,
        token: str,
        repo: str,
        branch: str = "main",
        timeout: int = 30,
    ) -> None:
        self.token = (token or "").strip()
        self.repo = (repo or "").strip().strip("/")
        self.branch = (branch or "main").strip()
        self.timeout = timeout

    def _headers(self) -> Dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _safe_error(self, exc: Exception) -> str:
        """กันไม่ให้ token หรือข้อมูลอ่อนไหวหลุดออกไปกับข้อความ error"""
        msg = str(exc)
        if self.token and self.token in msg:
            msg = msg.replace(self.token, "***REDACTED***")
        return msg

    def _url(self, path: str) -> str:
        clean_path = path.lstrip("/")
        return f"{self.API_BASE}/repos/{self.repo}/contents/{clean_path}"

    def is_configured(self) -> bool:
        return bool(self.token and "/" in self.repo)

    def get_file_sha(self, path: str) -> Optional[str]:
        if not self.is_configured():
            return None
        try:
            resp = requests.get(
                self._url(path),
                headers=self._headers(),
                params={"ref": self.branch},
                timeout=self.timeout,
            )
            if resp.status_code == 200:
                return resp.json().get("sha")
            return None
        except requests.RequestException:
            return None

    def list_files(self, folder: str = "", extensions: Optional[tuple[str, ...]] = None) -> List[Dict[str, Any]]:
        if not self.is_configured():
            return []
        try:
            resp = requests.get(
                self._url(folder),
                headers=self._headers(),
                params={"ref": self.branch},
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                return []
            items = resp.json()
            if not isinstance(items, list):
                return []
            results = []
            for item in items:
                if item.get("type") != "file":
                    continue
                name = item.get("name", "")
                if extensions and not name.lower().endswith(extensions):
                    continue
                results.append(
                    {
                        "name": name,
                        "path": item.get("path", ""),
                        "sha": item.get("sha", ""),
                        "size": item.get("size", 0),
                        "download_url": item.get("download_url", ""),
                    }
                )
            return results
        except requests.RequestException:
            return []

    def upload_bytes(
        self,
        path: str,
        content: bytes,
        commit_message: str = "Upload asset via Happy Paws Studio",
    ) -> Dict[str, Any]:
        if not self.is_configured():
            return {"ok": False, "error": "GitHub token หรือ repo ยังไม่ได้ตั้งค่า"}

        encoded = base64.b64encode(content).decode("utf-8")
        payload: Dict[str, Any] = {
            "message": commit_message,
            "content": encoded,
            "branch": self.branch,
        }
        existing_sha = self.get_file_sha(path)
        if existing_sha:
            payload["sha"] = existing_sha

        try:
            resp = requests.put(
                self._url(path),
                headers=self._headers(),
                json=payload,
                timeout=self.timeout,
            )
            if resp.status_code in (200, 201):
                data = resp.json()
                return {
                    "ok": True,
                    "path": path,
                    "sha": data.get("content", {}).get("sha", ""),
                    "download_url": data.get("content", {}).get("download_url", ""),
                }
            return {
                "ok": False,
                "status_code": resp.status_code,
                "error": self._safe_error(Exception(resp.text[:300])),
            }
        except requests.RequestException as exc:
            return {"ok": False, "error": self._safe_error(exc)}

    def delete_file(
        self,
        path: str,
        commit_message: str = "Delete asset via Happy Paws Studio",
    ) -> Dict[str, Any]:
        if not self.is_configured():
            return {"ok": False, "error": "GitHub token หรือ repo ยังไม่ได้ตั้งค่า"}

        sha = self.get_file_sha(path)
        if not sha:
            return {"ok": False, "error": f"ไม่พบไฟล์บน GitHub: {path}"}

        payload = {
            "message": commit_message,
            "sha": sha,
            "branch": self.branch,
        }
        try:
            resp = requests.delete(
                self._url(path),
                headers=self._headers(),
                json=payload,
                timeout=self.timeout,
            )
            if resp.status_code in (200, 204):
                return {"ok": True, "path": path}
            return {
                "ok": False,
                "status_code": resp.status_code,
                "error": self._safe_error(Exception(resp.text[:300])),
            }
        except requests.RequestException as exc:
            return {"ok": False, "error": self._safe_error(exc)}
