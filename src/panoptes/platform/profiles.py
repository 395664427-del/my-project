"""部署形态声明（011 FR-050/055）。

profile 是**声明**，不是能力探测：它说明同一套包/Recipe 在云端、本地、边缘、
气隙下哪些能力可用、数据驻留在哪里、断网时行为如何。实际 health 仍由能力注册表
按配置探测，两者不得混用。
"""

from __future__ import annotations

from pathlib import Path

import yaml

KINDS = ("cloud", "on_prem", "hybrid", "edge", "air_gapped")
REQUIRED = ("profile_id", "kind", "data_residency", "model_placement",
            "offline", "sync_policy", "capabilities")


class ProfileError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


def profiles_dir(repo_root: str | Path | None = None) -> Path:
    root = Path(repo_root) if repo_root else Path(__file__).resolve().parents[3]
    return root / "deploy" / "profiles"


def available(repo_root: str | Path | None = None) -> list[str]:
    directory = profiles_dir(repo_root)
    if not directory.is_dir():
        return []
    return sorted(path.stem for path in directory.glob("*.yml"))


def load(name: str, *, repo_root: str | Path | None = None) -> dict:
    target = profiles_dir(repo_root) / f"{name}.yml"
    if not target.is_file():
        raise ProfileError("profile_not_found", name)
    try:
        payload = yaml.safe_load(target.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        raise ProfileError("profile_invalid", f"{name}: {exc}") from exc
    if not isinstance(payload, dict):
        raise ProfileError("profile_invalid", f"{name}: top level must be an object")
    missing = [key for key in REQUIRED if key not in payload]
    if missing:
        raise ProfileError("profile_invalid", f"{name}: missing {missing}")
    if payload.get("kind") not in KINDS:
        raise ProfileError("profile_invalid", f"{name}: kind={payload.get('kind')!r}")
    caps = payload.get("capabilities") or {}
    for key in ("allowed_kinds", "central", "edge"):
        if not isinstance(caps.get(key), list):
            raise ProfileError("profile_invalid", f"{name}: capabilities.{key} must be a list")
    return payload


def active(settings, *, fallback: str = "on_prem") -> dict:
    name = str(getattr(settings, "deployment_profile", fallback) or fallback)
    try:
        return load(name, repo_root=getattr(settings, "repo_root", None))
    except ProfileError:
        # 配置写错时退回 on_prem 并如实标注，不让平台启动失败。
        try:
            payload = load(fallback, repo_root=getattr(settings, "repo_root", None))
        except ProfileError:
            # 056 实跑修复（2026-11-25）：容器镜像曾漏 deploy/profiles，回退文件也缺
            # → 未捕获 ProfileError 使 /api/agent/deployment 500。诚实降级不抛错。
            return {"profile_id": fallback, "degraded": True,
                    "degraded_reason": f"profile_not_found:{name}+{fallback}"}
        payload["degraded"] = True
        payload["degraded_reason"] = f"profile_not_found:{name}"
        return payload


def catalog(*, repo_root: str | Path | None = None) -> list[dict]:
    out = []
    for name in available(repo_root):
        try:
            out.append(load(name, repo_root=repo_root))
        except ProfileError as exc:
            out.append({"profile_id": name, "error": exc.detail or exc.code})
    return out
