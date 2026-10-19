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
import sys

from .config import get_settings


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m panoptes.platform",
                                description="九问百目 Panoptes 平台后端（003）")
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
    im.add_argument("--fast-model", default="deepseek-v4.1-flash")
    im.add_argument("--strong-model", default="glm-5.3-flash")

    bk = sub.add_parser("backup", help="备份 platform.db + secret.key（两者必须成对还原）")
    bk.add_argument("--note", default="命令行手动备份")

    args = p.parse_args(argv)
    settings = get_settings()

    if args.cmd == "serve":
        from .server import serve

        return serve(args.host, args.port)

    # 其余子命令都要用到库
    from .db import Database
    from .secrets import SecretBox, mask
    from . import repo

    db = Database(settings.db_path)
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
            print("✘ 口令至少 8 位", file=sys.stderr)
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
        repo.update_user(db, user["id"], {"password": args.password})
        repo.audit(db, action="admin_user_update", actor="cli", tenant_id=user["tenant_id"],
                   target=user["id"], detail="重置口令（命令行）")
        print("✔ 已重置口令；该用户此前签发的令牌已立即失效（token_epoch 已递增）")
        return 0
    if args.cmd == "backup":
        from . import vault

        info = vault.backup(settings, db, box, note=args.note)
        print(f"✔ 已备份到 var/{info['path']}（{info['size_bytes']} 字节）")
        print(f"  文件：{'、'.join(info['files'])}")
        print(f"  加密密钥指纹：{info['key_fingerprint']}"
              f"{'' if info['key_included'] else '  ⚠️ 未包含 secret.key —— 只还原库将无法解密已存密钥'}")
        print("  恢复提醒：platform.db 与 secret.key 必须成对还原。")
        print("  范围声明：本快照含**账号/配置/任务记录**，不含上传视频与任务产物"
              "（它们在 var/uploads、var/tasks，请单独做文件级或对象存储备份）。")
        return 0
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
        print("  提示：这会把本机 CLI 的网关凭证**复制一份**到平台库（加密）。"
              "想改为「只在运行时用环境变量」，就删掉这条系统配置："
              "前台「系统管理 → 系统模型 → 清空」，或直接删库中 model_configs 里 scope='system' 的行。")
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
    print("▶ Panoptes 平台自检")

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
    print(f"  · 系统模型 {'已配置：' + sysrow['label'] + '（' + sysrow['fast_model'] + ' / ' + sysrow['strong_model'] + '）' if sysrow else '未配置'}")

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
