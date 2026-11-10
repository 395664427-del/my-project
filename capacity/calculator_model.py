from __future__ import annotations
import math


def _up(x, step=1):
    return math.ceil(x / step) * step


def calc(p: dict) -> dict:
    users = p["users"]
    active = p["active_ratio"]
    apu = p["analyses_per_user"]
    vmin = p["avg_video_min"]
    cams = p["cameras"]
    cseg = p["cam_segments"]
    cmin = p["cam_segment_min"]
    proc_factor = p["processing_factor"]
    peak_share = p["peak_share"]
    peak_factor = p["peak_factor"]
    card = p["card_mode"] == "300I Duo"
    local = p["llm_mode"] == "本地 910B"
    ha = p["ha_mode"] == "是"
    reuse = p["infra_mode"] == "复用现有网络/机柜"
    retention = p["retention_days"]
    discount = p["existing_discount"]

    r = {}
    r["daily_user_jobs"] = users * apu
    r["daily_cam_jobs"] = cams * cseg
    r["daily_jobs"] = r["daily_user_jobs"] + r["daily_cam_jobs"]
    r["daily_video_min"] = r["daily_user_jobs"] * vmin + r["daily_cam_jobs"] * cmin
    r["avg_video_min"] = r["daily_video_min"] / r["daily_jobs"] if r["daily_jobs"] else 0
    r["avg_proc_min"] = r["avg_video_min"] * proc_factor + 1
    r["peak_jobs_hour"] = r["daily_jobs"] * peak_share
    r["avg_concurrent"] = r["peak_jobs_hour"] * r["avg_proc_min"] / 60
    r["peak_jobs"] = max(1, math.ceil(r["avg_concurrent"] * peak_factor))
    r["chat_concurrent"] = max(1, math.ceil(users * active * 0.20))
    r["llm_concurrency"] = r["peak_jobs"] + r["chat_concurrent"]
    r["slots_per_node"] = 4 if card else 3
    r["cpu_per_job"] = 6 if card else 8
    r["workers_base"] = math.ceil(r["peak_jobs"] / r["slots_per_node"])
    r["workers_total"] = r["workers_base"]
    api_nodes = 2 if ha else 1
    db_nodes = 2 if ha else 1
    switch_nodes = 0 if reuse else (2 if ha else 1)
    r["api_nodes"] = api_nodes
    r["db_nodes"] = db_nodes
    r["switch_nodes"] = switch_nodes
    r["total_vcpu"] = api_nodes * 8 + r["workers_total"] * 32 + db_nodes * 8 + 8 + 4
    r["total_ram"] = api_nodes * 32 + r["workers_total"] * 128 + db_nodes * 32 + 64 + 16
    r["cards"] = r["workers_total"] if card else 0
    r["llm_nodes"] = 4 if local else 0

    r["daily_storage_gb"] = (r["daily_video_min"] * 36) / 1024 + users * 0.1
    r["hot_tb"] = r["daily_storage_gb"] * retention * 1.5 / 1024
    r["hot_request_tb"] = _up(r["hot_tb"] * 1.2, 4)
    r["cold_tb"] = r["daily_storage_gb"] * 365 * 0.5 / 1024
    r["cold_request_tb"] = _up(r["cold_tb"], 4)

    r["daily_tokens_in"] = r["daily_video_min"] * 50000 + users * 360000
    r["daily_tokens_out"] = r["daily_video_min"] * 1200 + users * 24000
    r["peak_tps_in"] = r["daily_tokens_in"] * peak_share / 3600 * peak_factor * 1.1
    r["peak_tps_out"] = r["daily_tokens_out"] * peak_share / 3600 * peak_factor * 1.1
    r["design_tps_in"] = max(6500, _up(r["peak_tps_in"] * 1.2, 500))
    r["design_tps_out"] = max(500, _up(r["peak_tps_out"] * 1.2, 50))
    r["monthly_cloud"] = (r["daily_tokens_in"] * 30 / 1e6 * p["cloud_price_in"]
                          + r["daily_tokens_out"] * 30 / 1e6 * p["cloud_price_out"])

    # BOM
    storage_unit = 55000 if r["hot_request_tb"] <= 8 else 78000
    backup_qty = 1 if ha else 0
    items = [
        ("计算", "API/Web 节点", "8 vCPU / 32GB", api_nodes, 28000, 0.35),
        ("计算", "CV Worker 节点", "32 vCPU / 128GB", r["workers_total"], 68000, 0.85),
        ("AI", "Atlas 300I Duo", "96GB / 150W", r["cards"], 25000, 0.15),
        ("数据", "数据库节点", "8 vCPU / 32GB", db_nodes, 32000, 0.35),
        ("存储", "对象存储节点", "8 vCPU / 64GB / RAID6", 1, storage_unit, 0.55),
        ("存储", "备份 NAS", "冷归档", backup_qty, 38000, 0.25),
        ("运维", "管理/监控节点", "4 vCPU / 16GB", 1, 16000, 0.20),
        ("网络", "10GbE 交换机", "24×10GbE", switch_nodes, 18000, 0.15),
        ("网络", "防火墙/路由器", "1Gbps", 0 if reuse else 1, 22000, 0.10),
        ("机房", "机柜/PDU/UPS", "42U", 0 if reuse else 1, 45000, 0.05),
        ("LLM", "Atlas 800I A2", "8×910B 64GB", r["llm_nodes"], 700000, 8.0),
        ("网络", "200GE 交换机", "32×200GE", 1 if local else 0, 150000, 0.6),
        ("LLM", "LLM 网关", "4 vCPU / 16GB", 1, 20000, 0.15),
        ("机房", "配电/制冷扩容", "新增 32kW", 1 if local else 0, 250000, 0.0),
    ]
    capex = sum(q * price for _, _, _, q, price, _ in items)
    r["capex_sub"] = capex
    r["contingency"] = capex * 0.10
    r["capex_gross"] = capex * 1.10
    r["capex"] = capex * 1.10 * (1 - discount)

    power = sum(q * kw for _, _, _, q, _, kw in items)
    r["power_kw"] = power
    r["electricity_month"] = power * 1.5 * 720 * 0.8
    r["maintenance_month"] = r["capex"] * 0.06 / 12
    r["cloud_month"] = 0 if local else r["monthly_cloud"]
    r["opex_month"] = r["electricity_month"] + r["maintenance_month"] + r["cloud_month"]
    r["tco_3y"] = r["capex"] + r["opex_month"] * 36
    r["per_user_capex"] = r["capex"] / max(users, 1)
    return r


DEFAULT = dict(users=30, active_ratio=0.60, analyses_per_user=3, avg_video_min=3,
               cameras=4, cam_segments=1, cam_segment_min=5, processing_factor=2.5,
               peak_share=0.25, peak_factor=1.6, card_mode="300I Duo",
               llm_mode="华为云 MaaS", retention_days=30, ha_mode="否",
               infra_mode="复用现有网络/机柜", existing_discount=0.0,
               cloud_price_in=4.0, cloud_price_out=12.0)

TIERS = {
    "极简演示": dict(DEFAULT, users=20, analyses_per_user=2),
    "推荐演示": dict(DEFAULT),
    "标准 50": dict(DEFAULT, users=50, analyses_per_user=4, retention_days=90),
}

if __name__ == "__main__":
    for name, p in TIERS.items():
        r = calc(p)
        print(name, {k: round(r[k], 1) for k in ("daily_jobs", "peak_jobs", "workers_total",
              "total_vcpu", "cards", "hot_request_tb", "design_tps_in", "capex", "tco_3y")})
