#!/usr/bin/env python3
"""发布流水线（056 US7 FR-042 / SC-010）。

build → push 镜像 SWR/GHCR（digest 固定）→ 离线包上传 OBS →
GitHub/Gitee Release 附 install.sh + manifest.json + sha256（轻量）→ 双仓库同步。

硬规则（distribution-contract.md）：
- **重包不入 git Release**：镜像 tar/权重一律走 registry/OBS；git 只放轻量附件。
- 大小门：Gitee 单附件 ≤100MB、GitHub 单文件 ≤2GB；超限拒绝并引导 OBS/registry。
- 权重许可门（D-5/D-7）：license_cleared=false 不内嵌、不发布权重资产。
- 凭证纪律（宪法 VIII）：token 只经 env（CI secrets），绝不入仓库/落日志；
  报告只记渠道 host/base_url/auth 形态，不记值。
- 诚实：真实发布账号缺失 → 干跑/blocked 报告，**不冒充真实发布**（SC-010）。

单测经注入 runner/uploader/http 验证逻辑，无真实账号、无网络副作用。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

GITEE_RELEASE_LIMIT = 100 * 1024 * 1024        # Gitee 单附件 ≤100MB
GITHUB_RELEASE_LIMIT = 2 * 1024 * 1024 * 1024  # GitHub 单文件 ≤2GB
HEAVY_KINDS = {"image-tar", "weights"}          # 重包：永不入 git Release
LIGHT_KINDS = {"installer", "manifest", "checksum"}

SECRET_VARS = (
    "POSTGRES_PASSWORD", "MINIO_ROOT_PASSWORD", "PANOPTES_S3_SECRET_KEY",
    "PANOPTES_ADMIN_PASSWORD", "PANOPTES_BACKUP_PASSPHRASE", "PANOPTES_JWT_KEY",
    "PANOPTES_MEDIA_KEY", "PANOPTES_SECRET_KEY", "PANOPTES_GITHUB_TOKEN",
    "PANOPTES_GITEE_TOKEN", "PANOPTES_REGISTRY_PASSWORD",
)
_GENERIC_RE = re.compile(
    r"((?:password|passwd|passphrase|secret|token)\s*[=:]\s*)[^\s&\"']*"
    r"|(Authorization:\s*(?:token|Bearer)\s+)[^\s]*"
    r"|((?:access_token|private_token)=)[^&\s]*",
    re.IGNORECASE,
)


def redact(text: str, env: dict | None = None) -> str:
    """日志脱敏：已知敏感 env 值字面替换 + 通用 password=/token= 形态掩码。"""
    env = env if env is not None else dict(os.environ)
    for name in SECRET_VARS:
        value = env.get(name, "")
        if value:
            text = text.replace(value, "***")
    return _GENERIC_RE.sub(lambda m: (m.group(1) or m.group(2) or m.group(3)) + "***", text)


def say(message: str, env: dict | None = None) -> None:
    print(redact(message, env), flush=True)


def resolve_channels(env: dict, kind: str | None = None) -> list[dict]:
    """多源分发渠道解析（与 install.sh channel_lines 同口径）。

    默认 intl 优先（GitHub/GHCR）；PANOPTES_DIST_REGION=cn 时国内优先
    （Gitee/SWR/OBS），任一区域不可达由消费方回退另一区域。
    token 形态只记 auth 类别（pat_env/token_env/docker_login/signed_url），不记值。
    """
    region = env.get("PANOPTES_DIST_REGION", "intl")
    github = env.get("PANOPTES_DIST_GITHUB", "https://github.com/video-arts/panoptes")
    gitee = env.get("PANOPTES_DIST_GITEE", "")
    obs = env.get("PANOPTES_DIST_OBS", "")
    registry = env.get("PANOPTES_REGISTRY", "ghcr.io")
    swr = env.get("PANOPTES_SWR_REGISTRY", "")
    intl: list[dict] = [
        {"kind": "git", "host": "github", "base_url": github, "auth": "pat_env", "region": "intl"},
        {"kind": "registry", "host": "ghcr", "base_url": registry, "auth": "docker_login", "region": "intl"},
    ]
    cn: list[dict] = []
    if gitee:
        cn.append({"kind": "git", "host": "gitee", "base_url": gitee, "auth": "token_env", "region": "cn"})
    if swr:
        cn.append({"kind": "registry", "host": "swr", "base_url": swr, "auth": "docker_login", "region": "cn"})
    if obs:
        cn.append({"kind": "object-store", "host": "obs", "base_url": obs, "auth": "signed_url", "region": "cn"})
    ordered = (cn + intl) if region == "cn" else (intl + cn)
    if kind:
        ordered = [c for c in ordered if c["kind"] == kind]
    return ordered


def release_asset_gate(assets: list[dict], host: str) -> list[str]:
    """重包大小门 + 重包宿主规则。assets: [{name,size,kind}]。

    镜像 tar/权重（HEAVY_KINDS）无论大小都拒绝入 git Release（引导 OBS/registry）；
    轻量附件超平台限制（Gitee 100MB / GitHub 2GB）同样拒绝。
    """
    limit = GITEE_RELEASE_LIMIT if host == "gitee" else GITHUB_RELEASE_LIMIT
    errors: list[str] = []
    for asset in assets:
        name = asset.get("name", "?")
        kind = asset.get("kind", "")
        size = int(asset.get("size", 0))
        if kind in HEAVY_KINDS:
            errors.append(
                f"heavy asset refused for {host} git release: {name} "
                f"(kind={kind}); route to OBS/registry instead / 重包不入 git Release，走 OBS/registry")
        elif size > limit:
            errors.append(
                f"asset exceeds {host} release limit: {name} ({size} bytes > {limit}); "
                f"route to OBS/registry / 超限，走 OBS/registry")
    return errors


def weight_license_gate(weights: list[dict]) -> list[str]:
    """权重许可门（D-5/D-7）：未清许可不得内嵌/发布。"""
    errors = []
    for weight in weights:
        if weight.get("embedded") and not weight.get("license_cleared"):
            errors.append(f"weight not license-cleared: {weight.get('file')}")
    return errors


def credential_status(env: dict) -> dict:
    """各渠道凭证是否齐备（只报布尔，不报值）。缺失 → 对应步骤 blocked。"""
    return {
        "github": bool(env.get("PANOPTES_GITHUB_TOKEN")),
        "gitee": bool(env.get("PANOPTES_GITEE_TOKEN")),
        "registry": bool(env.get("PANOPTES_REGISTRY_USER") and env.get("PANOPTES_REGISTRY_PASSWORD")),
        "obs": bool(env.get("PANOPTES_S3_ACCESS_KEY") and env.get("PANOPTES_S3_SECRET_KEY")
                    and env.get("PANOPTES_S3_ENDPOINT")),
    }


def push_and_pin(image: str, registry_ref: str, runner=None) -> str:
    """docker push 后读 RepoDigests，返回 digest 固定引用（repo@sha256:…）。"""
    run = runner if runner is not None else subprocess.run
    run(["docker", "push", registry_ref], check=True)
    proc = run(["docker", "inspect", "--format", "{{index .RepoDigests 0}}", registry_ref],
               check=True, capture_output=True, text=True)
    digest_ref = (proc.stdout or "").strip()
    if "@sha256:" not in digest_ref:
        raise ValueError(f"no repo digest after push: {registry_ref}")
    return digest_ref


def default_obs_uploader(bundle_path: str, env: dict) -> dict:
    """OBS 上传（S3 兼容，boto3 可选依赖）。缺依赖/凭证 → 诚实抛错，不冒充。"""
    try:
        import boto3  # noqa: PLC0415 - 可选 storage extra
    except ImportError as exc:
        raise RuntimeError("boto3 missing (storage extra); OBS upload blocked") from exc
    endpoint = env.get("PANOPTES_S3_ENDPOINT", "")
    if not endpoint:
        raise RuntimeError("PANOPTES_S3_ENDPOINT missing; OBS upload blocked")
    client = boto3.client(
        "s3", endpoint_url=endpoint,
        aws_access_key_id=env.get("PANOPTES_S3_ACCESS_KEY", ""),
        aws_secret_access_key=env.get("PANOPTES_S3_SECRET_KEY", ""),
        region_name=env.get("PANOPTES_S3_REGION", "cn-north-4"),
    )
    bucket = env.get("PANOPTES_S3_BUCKET", "panoptes")
    key = f"releases/{Path(bundle_path).name}"
    client.upload_file(bundle_path, bucket, key)
    return {"bucket": bucket, "key": key,
            "sha256": hashlib.sha256(Path(bundle_path).read_bytes()).hexdigest()}


def git_release_create(host: str, owner_repo: str, tag: str, token: str, *,
                       http=None, name: str = "", body: str = "") -> dict:
    """GitHub/Gitee Release 创建（轻量附件另行上传）。token 经参数从 env 传入，
    不落日志。http 可注入（单测 mock）；默认 urllib。"""
    import urllib.request

    request_fn = http if http is not None else urllib.request.urlopen
    if host == "github":
        url = f"https://api.github.com/repos/{owner_repo}/releases"
        headers = {"Authorization": f"token {token}", "Accept": "application/vnd.github+json"}
    else:
        url = f"https://gitee.com/api/v5/repos/{owner_repo}/releases"
        headers = {"Content-Type": "application/json"}
    payload = {"tag_name": tag, "name": name or tag, "body": body}
    if host == "gitee":
        payload["access_token"] = token
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with request_fn(req) as resp:  # type: ignore[arg-type]
        return json.loads(resp.read().decode("utf-8"))


def sync_repos(remotes: list[str], tag: str, runner=None) -> list[str]:
    """双仓库同步：逐 remote push tag（凭证经 git credential helper/env，不入 URL）。"""
    run = runner if runner is not None else subprocess.run
    pushed = []
    for remote in remotes:
        run(["git", "push", remote, tag], check=True)
        pushed.append(remote)
    return pushed


def build_release_plan(version: str, env: dict, *, bundle_path: str = "",
                       weights: list[dict] | None = None,
                       light_assets: list[dict] | None = None) -> dict:
    """产出发布计划（文件态报告）。缺凭证的步骤 status=blocked + 原因；
    重包大小门/许可门错误进 gate_errors。绝不把 blocked 写成 success。"""
    creds = credential_status(env)
    channels = resolve_channels(env)
    weights = weights or []
    light_assets = light_assets or [
        {"name": "install.sh", "kind": "installer", "size": 0},
        {"name": "manifest.json", "kind": "manifest", "size": 0},
        {"name": "SHA256SUMS", "kind": "checksum", "size": 0},
    ]
    gate_errors = weight_license_gate(weights)
    steps: list[dict] = []
    steps.append({"id": "build", "action": "serial docker build (scripts/up_stack.sh, anti-OOM)",
                  "status": "planned"})
    registries = [c for c in channels if c["kind"] == "registry"]
    steps.append({
        "id": "push_registry", "channels": registries,
        "status": "planned" if creds["registry"] else "blocked",
        "reason": "" if creds["registry"] else "registry credentials missing (PANOPTES_REGISTRY_USER/PASSWORD)",
    })
    obs_channels = [c for c in channels if c["kind"] == "object-store"]
    obs_status = "planned"
    obs_reason = ""
    if not bundle_path:
        obs_status, obs_reason = "blocked", "no offline bundle provided (--bundle)"
    elif not creds["obs"]:
        obs_status, obs_reason = "blocked", "OBS credentials missing (PANOPTES_S3_ENDPOINT/ACCESS_KEY/SECRET_KEY)"
    elif not obs_channels:
        obs_status, obs_reason = "blocked", "PANOPTES_DIST_OBS not configured"
    steps.append({"id": "obs_upload", "channels": obs_channels, "bundle": bundle_path,
                  "status": obs_status, "reason": obs_reason})
    for host in ("github", "gitee"):
        errors = release_asset_gate(light_assets, host)
        has_channel = any(c["kind"] == "git" and c["host"] == host for c in channels)
        if not has_channel:
            status, reason = "blocked", f"{host} channel not configured"
        elif not creds[host]:
            status, reason = "blocked", f"{host} token missing (env)"
        elif errors:
            status, reason = "blocked", "; ".join(errors)
        else:
            status, reason = "planned", ""
        steps.append({"id": f"git_release_{host}", "host": host,
                      "assets": [a["name"] for a in light_assets],
                      "gate_errors": errors, "status": status, "reason": reason})
    steps.append({"id": "repo_sync", "action": "git push tag to GitHub + Gitee remotes",
                  "status": "planned" if (creds["github"] and creds["gitee"]) else "blocked",
                  "reason": "" if (creds["github"] and creds["gitee"])
                  else "both git tokens required for dual-repo sync"})
    blocked = [s["id"] for s in steps if s["status"] == "blocked"]
    return {"version": version, "channels": channels, "steps": steps,
            "gate_errors": gate_errors, "blocked": blocked,
            "real_publish": False,
            "note": "plan/dry-run only; real publish requires credentials and --execute "
                    "(干跑/计划，不冒充真实发布)"}


def execute_plan(plan: dict, env: dict, *, runner=None, uploader=None, http=None) -> dict:
    """执行 planned 步骤；blocked 步骤原样保留（不冒充）。返回真实结果报告。"""
    run = runner if runner is not None else subprocess.run
    results = []
    for step in plan["steps"]:
        if step["status"] != "planned":
            results.append(dict(step))
            continue
        done = dict(step)
        try:
            if step["id"] == "build":
                run(["bash", "scripts/up_stack.sh"], check=True)
                done["status"] = "done"
            elif step["id"] == "push_registry":
                digests = {}
                for channel in step["channels"]:
                    ref = f"{channel['base_url']}/{env.get('PANOPTES_REGISTRY_NAMESPACE', 'video-arts')}/panoptes-api:{plan['version']}"
                    digests[channel["host"]] = push_and_pin("panoptes-api:latest", ref, runner=run)
                done["image_digests"] = digests
                done["status"] = "done"
            elif step["id"] == "obs_upload":
                upload = uploader if uploader is not None else default_obs_uploader
                done["object"] = upload(step["bundle"], env)
                done["status"] = "done"
            elif step["id"].startswith("git_release_"):
                host = step["host"]
                token = env.get("PANOPTES_GITHUB_TOKEN" if host == "github" else "PANOPTES_GITEE_TOKEN", "")
                owner_repo = env.get("PANOPTES_RELEASE_REPO", "video-arts/panoptes")
                done["release"] = git_release_create(
                    host, owner_repo, f"v{plan['version']}", token, http=http,
                    name=f"v{plan['version']}", body="Lightweight installer assets; heavy packages on OBS/registry.")
                done["status"] = "done"
            elif step["id"] == "repo_sync":
                done["pushed"] = sync_repos(["github", "gitee"], f"v{plan['version']}", runner=run)
                done["status"] = "done"
        except Exception as exc:  # noqa: BLE001 - 失败诚实落报告，不冒充成功
            done["status"] = "failed"
            done["reason"] = redact(f"{type(exc).__name__}: {exc}", env)
        results.append(done)
    report = dict(plan)
    report["steps"] = results
    external = [s for s in results if s["id"] != "build"]
    report["real_publish"] = any(s["status"] == "done" for s in external)
    report["blocked"] = [s["id"] for s in results if s["status"] == "blocked"]
    report["failed"] = [s["id"] for s in results if s["status"] == "failed"]
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="056 US7 release pipeline (plan/dry-run by default)")
    parser.add_argument("--version", required=True)
    parser.add_argument("--bundle", default="", help="离线包路径（OBS 上传）")
    parser.add_argument("--weights-json", default="", help="权重清单 [{file,license_cleared,embedded}]")
    parser.add_argument("--assets-json", default="", help="轻量 git Release 附件 [{name,kind,size}]")
    parser.add_argument("--execute", action="store_true", help="真实执行（需凭证；缺失即 blocked）")
    parser.add_argument("--report", default="", help="报告 JSON 输出路径（默认 stdout）")
    args = parser.parse_args(argv)
    env = dict(os.environ)
    weights = json.loads(Path(args.weights_json).read_text(encoding="utf-8")) if args.weights_json else []
    assets = json.loads(Path(args.assets_json).read_text(encoding="utf-8")) if args.assets_json else None
    plan = build_release_plan(args.version, env, bundle_path=args.bundle,
                              weights=weights, light_assets=assets)
    if args.execute:
        report = execute_plan(plan, env)
    else:
        report = plan
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.report:
        Path(args.report).write_text(text + "\n", encoding="utf-8")
    say(text, env)
    if args.execute and (report.get("failed") or report.get("blocked")):
        return 2  # 诚实非零：有 blocked/failed，不冒充完整发布
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
