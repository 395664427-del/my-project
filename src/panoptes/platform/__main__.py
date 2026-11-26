"""`python -m panoptes.platform <子命令>`。

子命令：
    serve                     启动平台（网关 + 控制台静态站点）
    doctor                    环境自检：依赖、数据目录、密钥、引擎、模型配置、双语完备度
    create-user               增设用户（管理员用；口令直接给，不走邮件邀请）
    reset-password            重置某用户口令
    list-users                列出用户与租户
    import-local-model        把本机 Kimi Code CLI 网关写为**系统默认模型**（加密入库）
    backup                    把 platform.db 与 secret.key 一起快照（凭证保全，二者必须成对）
"""

from __future__ import annotations

import argparse
import os
import sys

from .config import DEFAULT_FAST_MODEL, DEFAULT_STRONG_MODEL, get_settings


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m panoptes.platform",
                                description="Video Arts 平台后端（003）")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="启动平台服务")
    s.add_argument("--host", default=None)
    s.add_argument("--port", type=int, default=None)

    sub.add_parser("doctor", help="环境自检")

    c = sub.add_parser("create-user", help="新增用户")
    c.add_argument("username")
    c.add_argument("password")
    c.add_argument("--display-name", default="")
    c.add_argument("--role", default="member", choices=["platform_admin", "tenant_admin", "member"])
    c.add_argument("--tenant", default="", help="租户 id（省略则加入管理员所在租户）")

    r = sub.add_parser("reset-password", help="重置口令")
    r.add_argument("username")
    r.add_argument("password")

    sub.add_parser("list-users", help="列出用户")

    im = sub.add_parser("import-local-model",
                        help="把本机 Kimi Code CLI / 环境变量里的网关写为系统默认模型（加密入库）")
    im.add_argument("--fast-model", default=DEFAULT_FAST_MODEL)
    im.add_argument("--strong-model", default=DEFAULT_STRONG_MODEL)

    bk = sub.add_parser("backup", help="备份关系库 + 三把密钥 + 对象清单（必须成对还原）")
    bk.add_argument("--note", default="命令行手动备份")

    sub.add_parser("migrate", help="执行数据库迁移并输出 dialect/版本/本次应用的版本")

    wk = sub.add_parser("worker", help="启动独立执行器（compose 的 worker 服务）")
    wk.add_argument("--workers", type=int, default=2)

    gc = sub.add_parser("gc", help="按租户保留期清理终态任务/产物（默认 dry-run）")
    gc.add_argument("--apply", action="store_true", help="真正删除（默认只统计）")
    gc.add_argument("--tenant", default="", help="只处理某个租户")

    ms = sub.add_parser("migrate-storage", help="把本地视频/产物迁移到对象存储")
    ms.add_argument("--apply", action="store_true", help="执行上传（默认 dry-run）")
    ms.add_argument("--verify", action="store_true", help="按清单校验对象存在性")
    ms.add_argument("--purge-local", action="store_true",
                    help="校验通过后删除本地副本（不可逆）")

    sub.add_parser("verify-objects", help="按 storage_objects 清单校验对象存在性")

    args = p.parse_args(argv)
    settings = get_settings()

    if args.cmd == "serve":
        from .server import serve

        return serve(args.host, args.port)

    if args.cmd == "worker":
        from .worker import main as worker_main

        return worker_main(args.workers)

    if args.cmd == "migrate":
        from .db import Database

        db0 = Database(settings.db_target)
        info = getattr(db0, "schema", {})
        print(f"✔ 迁移完成：dialect={info.get('dialect', db0.dialect)} "
              f"版本 {info.get('from')} → {info.get('to')}；"
              f"本次应用 {info.get('applied') or '无（已是最新）'}")
        return 0

    # 其余子命令都要用到库
    from .db import Database
    from .secrets import SecretBox, mask
    from . import repo

    db = Database(settings.db_target)
    box = SecretBox(settings.secret_key_path)

    if args.cmd == "doctor":
        return _doctor(settings, db, box)
    if args.cmd == "create-user":
        from . import modelconfig, security

        tenant_id = args.tenant
        if not tenant_id:
            admin = repo.get_user_by_username(db, settings.bootstrap_admin)
            if not admin:
                print("✘ 还没有管理员，请先运行 serve 完成引导", file=sys.stderr)
                return 1
            tenant_id = admin["tenant_id"]
        if not repo.get_tenant(db, tenant_id):
            print(f"✘ 租户不存在：{tenant_id}", file=sys.stderr)
            return 1
        if repo.get_user_by_username(db, args.username):
            print(f"✘ 用户名已存在：{args.username}", file=sys.stderr)
            return 1
        problem = security.password_problem(args.password)
        if problem:
            print(f"✘ {security.password_problem_message(problem, 'zh')}", file=sys.stderr)
            return 1
        user = repo.create_user(db, tenant_id=tenant_id, username=args.username,
                                password=args.password, display_name=args.display_name,
                                role=args.role)
        repo.audit(db, action="admin_user_create", actor="cli", tenant_id=tenant_id,
                   target=user["id"], detail=f"{args.username} role={args.role}（命令行）")
        print(f"✔ 已创建 {user['username']}（{args.role}），租户 {tenant_id}")
        print("  提示：该用户可自助配置模型（「模型与接入」页），未配置时用系统默认。")
        return 0
    if args.cmd == "reset-password":
        user = repo.get_user_by_username(db, args.username)
        if not user:
            print(f"✘ 用户不存在：{args.username}", file=sys.stderr)
            return 1
        # 056 LOW：重置口令同样走强度校验（与注册/改密单点一致），不再无校验直写。
        problem = security.password_problem(args.password)
        if problem:
            print(f"✘ {security.password_problem_message(problem, 'zh')}", file=sys.stderr)
            return 1
        repo.update_user(db, user["id"], {"password": args.password})
        repo.audit(db, action="admin_user_update", actor="cli", tenant_id=user["tenant_id"],
                   target=user["id"], detail="重置口令（命令行）")
        print("✔ 已重置口令；该用户此前签发的令牌已立即失效（token_epoch 已递增）")
        return 0
    if args.cmd == "backup":
        from . import vault
        from .storage import make_storage

        info = vault.backup(settings, db, box, note=args.note,
                            storage=make_storage(settings),
                            passphrase=os.environ.get("PANOPTES_BACKUP_PASSPHRASE", ""))
        print(f"✔ 已备份到 var/{info['path']}（{info['size_bytes']} 字节）")
        print(f"  文件：{'、'.join(info['files'])}")
        print(f"  加密密钥指纹：{info['key_fingerprint']}"
              f"{'' if info['key_included'] else '  ⚠️ 未包含 secret.key —— 只还原库将无法解密已存密钥'}")
        print("  恢复提醒：关系库与 secret.key 必须成对还原；对象内容请按对象存储自身备份策略保全。")
        return 0
    if args.cmd == "verify-objects":
        from . import vault
        from .storage import make_storage

        report = vault.verify_objects(db, make_storage(settings))
        print(f"对象清单 {report['total']} 条：缺失 {len(report['missing'])}，"
              f"大小不符 {len(report['size_mismatch'])}")
        for key in report["missing"][:20]:
            print(f"  ✘ 缺失 {key}")
        for row in report["size_mismatch"][:20]:
            print(f"  ✘ 大小不符 {row['key']}（记录 {row['expected']}，实际 {row['actual']}）")
        print("✔ 对象校验通过" if report["ok"] else "✘ 对象校验未通过")
        return 0 if report["ok"] else 1
    if args.cmd == "gc":
        from . import retention
        from .storage import make_storage

        storage = make_storage(settings)
        tenant = args.tenant or None
        result = (retention.apply(db, storage, tenant_id=tenant, settings=settings) if args.apply
                  else retention.plan(db, storage, tenant_id=tenant, audit=True, settings=settings))
        mode = "apply" if args.apply else "dry-run（未删除；留审计）"
        print(f"✔ GC {mode}：任务 {len(result['tasks'])} 个、视频 {len(result['videos'])} 个、"
              f"对象 {result['objects']} 个、{result['bytes']} 字节")
        if args.apply:
            print(f"  已删对象 {result.get('removed_objects', 0)} 个；失败 {len(result.get('errors') or [])} 个")
        return 0
    if args.cmd == "migrate-storage":
        from pathlib import Path

        from . import artifacts, repo as _repo, vault
        from .storage import make_storage, video_key

        storage = make_storage(settings)
        videos = [v for v in _repo.list_videos_all(db)]
        tasks = [t for t in _repo.tasks_with_status(db, "succeeded", "failed", "canceled")]
        pending_videos = [v for v in videos if not v.get("storage_key") and v.get("rel_path")]
        pending_tasks = [t for t in tasks if not t.get("storage_prefix") and t.get("run_dir")]
        if args.verify or args.purge_local:
            report = vault.verify_objects(db, storage)
            print(f"清单 {report['total']} 条：缺失 {len(report['missing'])}，"
                  f"大小不符 {len(report['size_mismatch'])}")
            if not report["ok"]:
                print("✘ 校验未通过：禁止 purge-local（先修复缺失对象）", file=sys.stderr)
                return 1
            if args.purge_local:
                removed = 0
                for v in videos:
                    rel = v.get("rel_path")
                    if not rel or not v.get("storage_key"):
                        continue
                    p = settings.var_dir / rel
                    if p.is_file():
                        p.unlink()
                        removed += 1
                for t in tasks:
                    if not t.get("storage_prefix"):
                        continue
                    root = settings.runs_dir / t["id"]
                    if root.is_dir():
                        import shutil

                        shutil.rmtree(root)
                        removed += 1
                print(f"✔ 已删除本地副本 {removed} 处（对象校验已通过）")
            else:
                print("✔ 对象校验通过")
            return 0
        if not args.apply:
            print(f"dry-run：待迁移视频 {len(pending_videos)} 个、待同步任务 {len(pending_tasks)} 个；"
                  "加 --apply 执行")
            return 0
        migrated, failed = 0, 0
        for v in pending_videos:
            src = settings.var_dir / v["rel_path"]
            if not src.is_file():
                failed += 1
                print(f"  ✘ 视频 {v['id']} 的本地文件不存在：{v['rel_path']}")
                continue
            key = video_key(v["tenant_id"], v["user_id"], v["id"], v["name"])
            try:
                info = storage.put(key, src, content_type="video/mp4",
                                   scope=(v["tenant_id"], v["user_id"]))
            except Exception as exc:  # noqa: BLE001
                failed += 1
                print(f"  ✘ 视频 {v['id']} 上传失败：{type(exc).__name__}")
                continue
            _repo.update_video_storage(db, v["id"], storage_key=key,
                                       sha256=str(info.get("sha256") or ""))
            _repo.upsert_storage_object(
                db, tenant_id=v["tenant_id"], user_id=v["user_id"], kind="original_video",
                object_key=key, size_bytes=int(info.get("size_bytes") or 0),
                sha256=str(info.get("sha256") or ""), content_type="video/mp4",
                video_id=v["id"])
            migrated += 1
        for t in pending_tasks:
            root = Path(t["run_dir"]) if Path(t["run_dir"]).is_absolute() else \
                settings.repo_root / t["run_dir"]
            if not root.is_dir():
                failed += 1
                continue
            result = artifacts.sync_to_storage(db, storage, t, root)
            _repo.set_task_manifest(db, t["id"], storage_prefix=result.get("prefix") or "",
                                    manifest=result.get("manifest") or {})
            migrated += 0 if not result.get("ok") else 1
            failed += len(result.get("errors") or [])
        print(f"✔ 迁移完成：成功 {migrated}，失败 {failed}（本地副本保留，可用 --purge-local 清理）")
        return 0 if failed == 0 else 1
    if args.cmd == "import-local-model":
        from . import modelconfig

        local = modelconfig._from_local(settings, "zh")
        if not local:
            print("✘ 本机未发现可用的网关配置（可设 PANOPTES_GATEWAY_BASE_URL / _API_KEY 后重试）",
                  file=sys.stderr)
            return 1
        preset = modelconfig.PRESET_BY_ID.get("huoshan", {})
        row = repo.upsert_model_config(
            db, scope="system", owner_id="", preset="huoshan",
            label=preset.get("label_zh", "火山方舟"), kind="openai",
            base_url=local.base_url, api_key_enc=box.encrypt(local.api_key),
            api_key_hint=mask(local.api_key),
            models=[m["id"] for m in preset.get("models", [])],
            fast_model=args.fast_model, strong_model=args.strong_model, updated_by="cli",
        )
        repo.audit(db, action="model_config_import_local", actor="cli", target=row["id"],
                   detail=f"source={local.preset} base_url={local.base_url}（命令行）")
        print(f"✔ 系统默认模型已写入：{row['label']} · {row['fast_model']} / {row['strong_model']}")
        print(f"  网关 {row['base_url']}")
        print(f"  凭证已加密入库（{row['api_key_hint']}，密钥文件 0600）；未登录用户将默认使用它。")
        print("  ⚠️ 该档案尚未通过多模态测试：到「系统管理 → 系统模型档案」点「测试」，"
              "通过前全流程分析会被拒绝（model_not_verified）。")
        print("  提示：这会把本机 CLI 的网关凭证**复制一份**到平台库（加密）。"
              "想改为「只在运行时用环境变量」，就删掉这条系统配置："
              "前台「系统管理 → 系统模型 → 清空」，或直接删库中 model_profiles 里 scope='system' 的行。")
        return 0
    if args.cmd == "list-users":
        rows = repo.list_users(db)
        if not rows:
            print("（还没有用户）")
            return 0
        print(f"{'用户名':<16} {'角色':<16} {'租户':<18} 语言  启用  模型配置")
        for u in rows:
            print(f"{u['username']:<16} {u['role']:<16} {u.get('tenant_name',''):<18} "
                  f"{(u.get('lang') or '—'):<5} {'是' if u['enabled'] else '否':<5} "
                  f"{u.get('model_source') or '（用系统默认）'}")
        return 0
    return 1


def _doctor(settings, db, box) -> int:
    """自检：每一项都给出"能/不能"与下一步，不打印任何凭证内容。"""
    from . import modelconfig, repo
    from .messages import audit as messages_audit

    ok = True
    print("▶ Video Arts 平台自检")

    print(f"  · 数据目录 {settings.var_dir}")
    print(f"  · 数据库   {settings.db_path}（{'存在' if settings.db_path.exists() else '新建'}）")

    try:
        key_ok = box.available()
    except Exception:
        key_ok = False
    print(f"  · 密钥箱   {'可用（密钥文件 0600）' if key_ok else '不可用 —— 用户自配密钥无法加密存储'}")
    ok &= key_ok

    users = repo.list_users(db)
    admins = [u for u in users if u["role"] == "platform_admin"]
    print(f"  · 账号     {len(users)} 个用户 / {len(repo.list_tenants(db))} 个租户；"
          f"平台管理员 {len(admins)} 个：{', '.join(u['username'] for u in admins) or '（无）'}")
    ok &= bool(admins)
    if settings.insecure_default_admin():
        print("    ⚠️ 仍在使用默认管理员口令，部署前请修改（PANOPTES_ADMIN_PASSWORD 或前台改密）")

    from . import vault

    bad = vault.audit_readability(db, box)
    backups = vault.list_backups(settings)
    fp = vault.fingerprint(settings.secret_key_path)
    print(f"  · 凭证保全 加密密钥指纹 {fp or '（未生成）'}；备份 {len(backups)} 份"
          f"{'（最近 ' + backups[0]['name'] + '）' if backups else ''}")
    if bad:
        print(f"    ✘ 有 {len(bad)} 条已存模型配置**无法解密**（密钥文件被换过或丢失）："
              f"{'、'.join(r['owner'] for r in bad)} —— 这些用户需要重新填写 API Key")
        ok = False
    elif not backups:
        print("    ⚠️ 还没有备份：建议跑 `panoptes.platform backup`（db 与 secret.key 必须成对）")

    cov = messages_audit()
    print(f"  · 双语     {cov['total']} 条平台文案，缺翻 {len(cov['missing'])} 条")
    ok &= cov["ok"]

    local = modelconfig._from_local(settings)
    print(f"  · 本机网关 {'可用：' + local.base_url if local else '不可用'}"
          "（管理员可在「系统管理」一键导入为系统默认）")
    sysrow = repo.get_model_config(db, "system")
    if sysrow:
        verified = modelconfig.profile_verified(sysrow)
        print(f"  · 系统模型 已配置：{sysrow['label']}（{sysrow['fast_model']} / {sysrow['strong_model']}）"
              f" · {'多模态已验证' if verified else '未验证——analyze 会被拒绝'}")
        if not verified:
            print("    ⚠️ 到「系统管理 → 系统模型档案」点「测试」（快/强各一次带图调用）后才能用于全流程分析")
    else:
        print("  · 系统模型 未配置")

    from ..media.probe import _run  # noqa: PLC0415  仅用于探测 ffprobe 是否存在

    try:
        _run(["ffprobe", "-version"], timeout=10)
        print("  · ffprobe  可用（上传素材体检依赖它）")
    except Exception:
        print("  ✘ ffprobe 不可用：上传的视频无法做解码实测体检")
        ok = False

    print("✔ 自检通过" if ok else "✘ 自检未通过：见上面带 ✘ 的条目")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
