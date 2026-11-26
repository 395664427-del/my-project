#!/usr/bin/env python3
"""Minimal platform client for the probe harness (stdlib first).

Auth resolution order:

1. `platform.token_file` in the suite (or `PANOPTES_SESSION_FILE`);
2. `platform.token_env` env var holding the raw session token;
3. explicit `platform.username` + `platform.password_env`;
4. the platform's own configured bootstrap credentials (`PANOPTES_BOOTSTRAP_*`
   or repo `.env`, read through `panoptes.platform.config.get_settings()`).

No credential is ever printed or written to the run directory.  A 401 triggers
exactly one re-authentication attempt, so long batches survive short token TTLs.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from .suite import Platform


class ApiError(Exception):
    def __init__(self, status: int, code: str, detail: str = "", body: Any = None):
        super().__init__(f"HTTP {status} {code}: {detail or ''}".strip())
        self.status = status
        self.code = code
        self.detail = detail
        self.body = body


class AuthError(ApiError):
    pass


class Client:
    def __init__(self, platform: Platform, *, repo_root: Path | None = None):
        self.platform = platform
        self.base_url = platform.base_url.rstrip("/")
        self.repo_root = Path(repo_root or Path.cwd())
        self.token = ""
        self.auth_source = ""
        self._authenticate()

    # -- auth --------------------------------------------------------------
    def _authenticate(self) -> None:
        token = self._token_from_file()
        if token:
            self.token, self.auth_source = token, "token_file"
            return
        env_name = self.platform.token_env
        token = os.environ.get(env_name, "").strip() if env_name else ""
        if token:
            self.token, self.auth_source = token, f"env:{env_name}"
            return
        if self.platform.username:
            password = os.environ.get(self.platform.password_env, "")
            if not password:
                raise AuthError(0, "missing_password",
                                f"未设置环境变量 {self.platform.password_env}")
            self._login(self.platform.username, password, source="explicit")
            return
        self._login_bootstrap()

    def _token_from_file(self) -> str:
        raw = self.platform.token_file or os.environ.get("PANOPTES_SESSION_FILE", "")
        if not raw:
            return ""
        path = Path(raw).expanduser()
        if not path.is_file():
            return ""
        return path.read_text(encoding="utf-8").strip()

    def _login_bootstrap(self) -> None:
        try:
            from panoptes.platform.config import get_settings
        except Exception as exc:  # noqa: BLE001
            raise AuthError(0, "no_credentials",
                            "没有 token，也无法导入 panoptes 读取 bootstrap 账号；"
                            "请设置 PANOPTES_SESSION_TOKEN 或 platform.token_file") from exc
        settings = get_settings()
        user = getattr(settings, "bootstrap_admin", "") or ""
        password = getattr(settings, "bootstrap_password", "") or ""
        if not user or not password:
            raise AuthError(0, "no_credentials", "平台未配置 bootstrap 账号")
        self._login(user, password, source="bootstrap")

    def _login(self, username: str, password: str, *, source: str) -> None:
        payload = {"username": username, "password": password}
        try:
            body = self._request("POST", "/api/auth/login", json_body=payload,
                                 auth=False, timeout=30)
        except ApiError as exc:
            raise AuthError(exc.status, exc.code, f"登录失败: {exc.detail}") from exc
        token = str(body.get("token") or "")
        if not token:
            raise AuthError(0, "login_no_token", "登录返回里没有 token")
        self.token = token
        self.auth_source = source

    # -- transport ---------------------------------------------------------
    def _headers(self, *, auth: bool = True, extra: dict | None = None) -> dict:
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "x-panoptes-client": self.platform.client_header,
        }
        if auth and self.token:
            headers["Cookie"] = f"panoptes_session={self.token}"
        headers.update(extra or {})
        return headers

    def _request(self, method: str, path: str, *, json_body: Any = None,
                 headers: dict | None = None, auth: bool = True,
                 timeout: float = 60, retry_auth: bool = True) -> Any:
        data = None
        if json_body is not None:
            data = json.dumps(json_body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.base_url + path, data=data, method=method,
                                     headers=self._headers(auth=auth, extra=headers))
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            code, detail = f"http_{exc.code}", raw[:400]
            try:
                err = (json.loads(raw) or {}).get("error") or {}
                code = str(err.get("code") or code)
                detail = str(err.get("message") or detail)
            except json.JSONDecodeError:
                pass
            if exc.code == 401 and auth and retry_auth:
                self._authenticate()
                return self._request(method, path, json_body=json_body, headers=headers,
                                     auth=auth, timeout=timeout, retry_auth=False)
            if exc.code == 401:
                raise AuthError(exc.code, code, detail) from exc
            raise ApiError(exc.code, code, detail) from exc
        except urllib.error.URLError as exc:
            raise ApiError(0, "unreachable", str(exc.reason)) from exc
        if not raw.strip():
            return {}
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ApiError(0, "bad_json", raw[:200]) from exc

    # -- endpoints ---------------------------------------------------------
    def health(self) -> dict:
        return self._request("GET", "/api/health", timeout=10)

    def list_videos(self, media_kind: str = "video") -> list[dict]:
        body = self._request("GET", f"/api/videos?media_kind={urllib.parse.quote(media_kind)}")
        return list(body.get("videos") or [])

    def create_conversation(self, title: str) -> dict:
        body = self._request("POST", "/api/conversations", json_body={"title": title[:120]})
        return body.get("conversation") or {}

    def conversation(self, conversation_id: str) -> dict:
        return self._request("GET", f"/api/conversations/{conversation_id}")

    def chat_async(self, *, conversation_id: str, text: str, video_ids: list[str],
                   lang: str, effort: str, mode: str, timeout: float = 120,
                   profile_id: str = "", model: str = "") -> dict:
        body = {
            "conversation_id": conversation_id,
            "text": text,
            "video_ids": video_ids,
            "effort": effort,
            "mode": mode,
            "respond_async": True,
        }
        if profile_id:
            body["model_profile_id"] = profile_id
        if model:
            body["model"] = model
        return self._request("POST", f"/api/agent/chat?lang={urllib.parse.quote(lang)}",
                             json_body=body, headers={"Prefer": "respond-async"},
                             timeout=timeout)

    def chat_sync(self, *, conversation_id: str, text: str, video_ids: list[str],
                  lang: str, effort: str, mode: str, timeout: float = 600,
                  profile_id: str = "", model: str = "") -> dict:
        body = {
            "conversation_id": conversation_id,
            "text": text,
            "video_ids": video_ids,
            "effort": effort,
            "mode": mode,
        }
        if profile_id:
            body["model_profile_id"] = profile_id
        if model:
            body["model"] = model
        return self._request("POST", f"/api/agent/chat?lang={urllib.parse.quote(lang)}",
                             json_body=body, timeout=timeout)

    def run_view(self, run_id: str) -> dict:
        return self._request("GET", f"/api/agent/runs/{urllib.parse.quote(run_id)}")

    def run_trace(self, run_id: str) -> dict:
        return self._request("GET", f"/api/agent/runs/{urllib.parse.quote(run_id)}/trace",
                             timeout=120)

    def run_events(self, run_id: str) -> dict:
        return self._request("GET", f"/api/agent/runs/{urllib.parse.quote(run_id)}/events",
                             headers={"Accept": "application/json"}, timeout=120)

    def list_runs(self, limit: int = 50) -> list[dict]:
        body = self._request("GET", f"/api/agent/runs?limit={int(limit)}")
        return list(body.get("runs") or [])

    # -- upload ------------------------------------------------------------
    def upload_video(self, path: str | Path, *, timeout: float = 900) -> dict:
        path = Path(path)
        if not path.is_file():
            raise ApiError(0, "missing_file", str(path))
        try:
            import requests  # type: ignore
        except Exception as exc:  # noqa: BLE001
            raise ApiError(0, "upload_needs_requests",
                           "上传需要 requests（本仓库 venv 自带）；也可先用 "
                           "scripts/import_local_videos.py 离线登记") from exc
        url = self.base_url + "/api/videos"
        with open(path, "rb") as handle:
            resp = requests.post(
                url,
                headers={"Cookie": f"panoptes_session={self.token}",
                         "x-panoptes-client": self.platform.client_header,
                         "Accept": "application/json"},
                files={"file": (path.name, handle, "video/mp4")},
                timeout=timeout,
            )
        if resp.status_code == 401:
            self._authenticate()
            return self.upload_video(path, timeout=timeout)
        if resp.status_code not in (200, 201):
            try:
                err = (resp.json() or {}).get("error") or {}
            except Exception:  # noqa: BLE001
                err = {}
            raise ApiError(resp.status_code, str(err.get("code") or "upload_failed"),
                           str(err.get("message") or resp.text[:300]))
        return (resp.json() or {}).get("video") or {}

    # -- convenience -------------------------------------------------------
    def conversation_messages(self, conversation_id: str) -> tuple[list[dict], bool]:
        body = self.conversation(conversation_id)
        return list(body.get("messages") or []), bool(body.get("running"))


def video_id_of(video: dict) -> str:
    return str(video.get("id") or video.get("video_id") or "")
