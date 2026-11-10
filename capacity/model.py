"""50 并发容量模型（可复算底稿）。

所有对外数字由本文件计算，Excel 只做呈现。价格与硬件规格是 2026-11 的**估算/公开资料量级**，
在 `PRICES` 中集中维护；标注 C 级（估算）的数字不得当作厂商报价。
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, asdict, field

# ---------------------------------------------------------------------------
# 1. 口径与假设（Excel「02_口径与假设」逐条展示）
# ---------------------------------------------------------------------------

CONCURRENCY = {
    "在线会话并发": 50,
    "活跃会话（60%）": 30,
    "同时分析任务（设计峰值）": 12,
    "同时对话/取证回合（设计峰值）": 8,
    "同时 LLM 请求（含重试余量）": 40,
    "极端同时提交（压力测试）": 50,
}

PROFILE = {
    "每用户每日分析数": 4,
    "每日分析任务": 200,
    "每日对话回合": 1000,          # 50 用户 × 20 回合
    "高峰小时占日量": 0.25,
    "峰值系数（相对高峰均值）": 1.6,
    "月工作日": 30,
    "平均视频时长_分钟": 3.0,
    "存储热保留_天": 90,
    "冷归档_月": 12,
}

# 任务类别：计数来自每日 200 次分析的构成；时延/token 来自仓库实测锚点（见 12_来源）。
JOBS = [
    {
        "code": "A",
        "name": "短交通深析（≤60s）",
        "share": 0.60,
        "duration_min": 0.71,
        "e2e_s": 507.0,            # 42.58s 路口 P0–P6 实测 507s（P3P4 436s，本地 CPU）
        "e2e_s_card": 456.0,       # 估算：检测/解码卸载后 -10%
        "cpu_core_min": 32.0,      # 估算：436s × ~4 有效核 + 渲染/转码
        "cpu_core_min_card": 29.0,
        "calls": 30,
        "tokens_in": 80000,        # 冷跑保守值（官方 9,758 为 28/30 窗口缓存命中；审计估冷跑 20–30 次调用）
        "tokens_out": 2500,
        "artifact_mb": 30,         # 实测 30–36 MB/分析分钟（含源视频），0.71 min
        "evidence": "HANDOFF-2026-10-31.md:190-192；run_log e2e 507.157s；审计：冷跑 20–30 次调用",
    },
    {
        "code": "B",
        "name": "长交通深析（5–15min）",
        "share": 0.15,
        "duration_min": 7.8,
        "e2e_s": 1063.0,           # 468s 视频 878.8/1246.0s 的中值
        "e2e_s_card": 957.0,       # -10%
        "cpu_core_min": 50.0,      # 估算：P3P4 445–918s × ~4 核
        "cpu_core_min_card": 45.0,
        "calls": 192,              # 137–248 的中值
        "tokens_in": 466000,       # 328k–604k 的中值
        "tokens_out": 8300,
        "artifact_mb": 300,        # 7.8 min × 30–36 MB/min（含源视频）
        "evidence": "recon/04-pipeline-coupling.md:415（468.42s 实测）",
    },
    {
        "code": "C",
        "name": "统计/区域监测（≈3min）",
        "share": 0.25,
        "duration_min": 3.07,
        "e2e_s": 280.0,            # 183.83s 视频统计 279.6/254.5/283.1s
        "e2e_s_card": 168.0,       # 估算：检测卸载 -40%
        "cpu_core_min": 37.0,      # 估算：检测主导
        "cpu_core_min_card": 13.0, # -65%
        "calls": 0.5,
        "tokens_in": 500,
        "tokens_out": 100,
        "artifact_mb": 120,
        "evidence": "specs/013-baseline.md:13-18；detection 主导",
    },
    {
        "code": "D",
        "name": "对话/取证（每回合）",
        "share": None,             # 不计入分析任务；单独按回合建模
        "duration_min": None,
        "e2e_s": 45.0,             # 19–67s 的典型值
        "e2e_s_card": 45.0,
        "cpu_core_min": 2.0,
        "cpu_core_min_card": 2.0,
        "calls": 2.5,
        "tokens_in": 18000,
        "tokens_out": 1200,
        "artifact_mb": 5,
        "evidence": "specs/025/027/028：单轮 19–67s；视觉 1–3 次",
    },
]

# ---------------------------------------------------------------------------
# 2. 硬件/价格假设（C 级估算；采购前必须用厂商报价替换）
# ---------------------------------------------------------------------------

PRICES = {
    "api_node": 28_000,
    "worker_node": 68_000,
    "worker_node_cpu_only": 68_000,
    "ascend_300i_duo": 25_000,
    "db_node": 32_000,
    "storage_node": 78_000,
    "backup_nas": 38_000,
    "mgmt_node": 16_000,
    "switch_10g": 18_000,
    "firewall": 22_000,
    "rack_power": 45_000,
    "atlas_800i_a2": 700_000,
    "llm_gateway": 20_000,
    "power_cooling_upgrade": 250_000,
    "switch_200g": 150_000,
    "kwh_price": 0.8,
    "pue": 1.5,
    "maintenance_rate": 0.06,      # 年维保/台，按 capex 比例（估算）
    "years": 3,
    # DeepSeek 官方 deepseek-flash：闲时 1/4，峰时 2/8（元/百万 token）。
    # 华为云 MaaS 报价未公开，按官方价 1.5–2× 作为基准估算。
    "cloud_in_per_m": 4.0,
    "cloud_out_per_m": 12.0,
    "cloud_in_per_m_low": 2.0,
    "cloud_out_per_m_low": 8.0,
    "cloud_in_per_m_high": 8.0,
    "cloud_out_per_m_high": 24.0,
}

# 设备功耗（kW，估算）
POWER_KW = {
    "api_node": 0.35,
    "worker_node": 0.85,
    "worker_node_cpu_only": 0.85,
    "storage_node": 0.55,
    "db_node": 0.35,
    "mgmt_node": 0.20,
    "switch_10g": 0.15,
    "firewall": 0.10,
    "atlas_800i_a2": 8.0,
    "switch_200g": 0.60,
}


@dataclass
class BomLine:
    category: str
    item: str
    spec: str
    qty: int
    unit_price: float
    kind: str                  # capex / opex_month
    note: str = ""
    grade: str = "C"
    power_kw: float = 0.0
    months: int = 1

    @property
    def amount(self) -> float:
        return self.qty * self.unit_price * (self.months if self.kind == "opex_month" else 1)

    @property
    def power(self) -> float:
        return self.qty * self.power_kw


def _bom(card: bool, local_llm: bool) -> list[BomLine]:
    """生成 BOM；card=False 即 CPU-only 变体。"""
    lines: list[BomLine] = [
        BomLine("计算", "API/Web 节点", "8 vCPU / 32GB / 2×480GB SSD / 双电源", 2,
                PRICES["api_node"], "capex", "双活，前置 Caddy", "C", POWER_KW["api_node"]),
        BomLine("计算", "CV Worker 节点", "32 vCPU / 128GB / 2×1.92TB NVMe / 10GbE", 3 if card else 4,
                PRICES["worker_node"], "capex", "分析任务执行；N+1", "C", POWER_KW["worker_node"]),
        BomLine("计算", "数据库节点", "8 vCPU / 32GB / 2×960GB NVMe", 2,
                PRICES["db_node"], "capex", "PostgreSQL 主备", "C", POWER_KW["db_node"]),
        BomLine("存储", "对象存储节点", "8 vCPU / 64GB / 12×4TB RAID6 / 10GbE", 1,
                PRICES["storage_node"], "capex", "MinIO/S3，40TB 物理可用，申请 16TB 热区", "C", POWER_KW["storage_node"]),
        BomLine("存储", "备份 NAS", "16TB 可用 / 10GbE", 1,
                PRICES["backup_nas"], "capex", "冷归档/快照", "C", 0.25),
        BomLine("管理", "管理/监控节点", "4 vCPU / 16GB / 500GB", 1,
                PRICES["mgmt_node"], "capex", "Prometheus/Grafana/日志", "C", POWER_KW["mgmt_node"]),
        BomLine("网络", "10GbE 交换机", "24×10GbE + 4×25GbE 上行", 2,
                PRICES["switch_10g"], "capex", "堆叠/冗余", "C", POWER_KW["switch_10g"]),
        BomLine("网络", "防火墙/路由器", "1Gbps 出口 / VPN", 1,
                PRICES["firewall"], "capex", "OpenLab 边界", "C", POWER_KW["firewall"]),
        BomLine("机房", "机柜/PDU/UPS", "42U 机柜 ×1，8kW PDU，UPS 15min", 1,
                PRICES["rack_power"], "capex", "方案 A 单柜；方案 B 需扩容", "C", 0.05),
    ]
    if card:
        lines.insert(2, BomLine("AI 加速", "Atlas 300I Duo 推理卡", "2×Ascend 310P / 96GB LPDDR4X / 150W", 3,
                                PRICES["ascend_300i_duo"], "capex", "每台 Worker 1 张；检测+解码卸载", "B", 0.15))
    if local_llm:
        lines += [
            BomLine("LLM", "Atlas 800I A2 推理服务器", "8×Ascend 910B 64GB / 512GB HBM / 8×200GE", 4,
                    PRICES["atlas_800i_a2"], "capex", "552B W8A8 每副本 16 卡 × 2 副本；严格 1P1D+N+1 需 8 节点", "C", POWER_KW["atlas_800i_a2"]),
            BomLine("LLM", "LLM 网关/负载均衡", "4 vCPU / 16GB / 双电源", 1,
                    PRICES["llm_gateway"], "capex", "OpenAI 兼容网关、限流、重试", "C", 0.15),
            BomLine("网络", "200GE 交换机", "32×200GE / 冗余电源", 1,
                    PRICES["switch_200g"], "capex", "910B 节点互联", "C", POWER_KW["switch_200g"]),
            BomLine("机房", "配电/制冷扩容", "新增 32kW IT 负载，2 柜", 1,
                    PRICES["power_cooling_upgrade"], "capex", "方案 B 必需", "C", 0.0),
        ]
    return lines


def _monthly_opex(lines: list[BomLine], cloud_monthly: float) -> dict:
    electricity = 0.0
    maintenance = 0.0
    capex = 0.0
    for ln in lines:
        if ln.kind == "capex":
            capex += ln.amount
            maintenance += ln.amount * PRICES["maintenance_rate"] / 12.0
            electricity += ln.power * PRICES["pue"] * 720 * PRICES["kwh_price"]
    return {
        "capex": capex,
        "maintenance_month": maintenance,
        "electricity_month": electricity,
        "cloud_month": cloud_monthly,
        "total_month": maintenance + electricity + cloud_monthly,
    }


def build() -> dict:
    # ---- 需求 ----
    daily_jobs = PROFILE["每日分析任务"]
    for j in JOBS:
        if j["share"] is not None:
            j["count_day"] = round(daily_jobs * j["share"], 1)
            j["count_peak_h"] = round(j["count_day"] * PROFILE["高峰小时占日量"], 2)
        else:
            j["count_day"] = PROFILE["每日对话回合"]
            j["count_peak_h"] = round(PROFILE["每日对话回合"] * PROFILE["高峰小时占日量"], 1)

    jobs = [j for j in JOBS if j["share"] is not None]
    chats = next(j for j in JOBS if j["code"] == "D")

    daily = {
        "video_min": sum(j["count_day"] * j["duration_min"] for j in jobs),
        "wall_h": sum(j["count_day"] * j["e2e_s"] for j in jobs) / 3600,
        "cpu_core_h": sum(j["count_day"] * j["cpu_core_min"] for j in jobs) / 60,
        "cpu_core_h_card": sum(j["count_day"] * j["cpu_core_min_card"] for j in jobs) / 60,
        "tokens_in": sum(j["count_day"] * j["tokens_in"] for j in jobs) + chats["count_day"] * chats["tokens_in"],
        "tokens_out": sum(j["count_day"] * j["tokens_out"] for j in jobs) + chats["count_day"] * chats["tokens_out"],
        "calls": sum(j["count_day"] * j["calls"] for j in jobs) + chats["count_day"] * chats["calls"],
        "artifact_gb": (sum(j["count_day"] * j["artifact_mb"] for j in jobs)
                        + chats["count_day"] * chats["artifact_mb"]) / 1024,
        "storage_gb": (sum(j["count_day"] * j["artifact_mb"] for j in jobs)
                       + chats["count_day"] * chats["artifact_mb"]) / 1024,
    }

    peak = {
        "jobs_concurrent_avg": sum(j["count_peak_h"] * j["e2e_s"] for j in jobs) / 3600,
        "chat_concurrent_avg": chats["count_peak_h"] * chats["e2e_s"] / 3600,
        "tokens_in_tps": sum(j["count_peak_h"] * j["tokens_in"] for j in jobs) / 3600
                          + chats["count_peak_h"] * chats["tokens_in"] / 3600,
        "tokens_out_tps": sum(j["count_peak_h"] * j["tokens_out"] for j in jobs) / 3600
                           + chats["count_peak_h"] * chats["tokens_out"] / 3600,
    }
    # 更精确的瞬时速率：并发数 × 单任务 token / 单任务时长
    # 12 个并发分析按日构成分摊（A 7.2 / B 1.8 / C 3），加 8 个对话回合。
    peak_jobs = CONCURRENCY["同时分析任务（设计峰值）"]
    mix_peak = {j["code"]: peak_jobs * j["share"] for j in jobs}
    peak["token_in_tps_instant"] = (
        sum(mix_peak[j["code"]] * j["tokens_in"] / j["e2e_s"] for j in jobs)
        + CONCURRENCY["同时对话/取证回合（设计峰值）"] * chats["tokens_in"] / chats["e2e_s"]
    )
    peak["token_out_tps_instant"] = (
        sum(mix_peak[j["code"]] * j["tokens_out"] / j["e2e_s"] for j in jobs)
        + CONCURRENCY["同时对话/取证回合（设计峰值）"] * chats["tokens_out"] / chats["e2e_s"]
    )
    peak["jobs_concurrent_design"] = round(peak["jobs_concurrent_avg"] * PROFILE["峰值系数（相对高峰均值）"])
    peak["chat_concurrent_design"] = round(
        peak["chat_concurrent_avg"] * 2.5, 1)
    peak["llm_requests_concurrent"] = peak["jobs_concurrent_design"] + peak["chat_concurrent_design"]
    # 设计吞吐：模型瞬时值 × 1.25 得 6,500；工程下限取 7,000（不是公式产物）
    peak["design_in_tps"] = max(7000, math.ceil(peak["token_in_tps_instant"] * 1.25 / 500) * 500)
    peak["design_out_tps"] = max(500, math.ceil(peak["token_out_tps_instant"] * 1.25 / 50) * 50)
    peak["design_tpm"] = peak["design_in_tps"] * 60
    peak["quota_tpm"] = math.ceil(peak["design_tpm"] * 1.2 / 100_000) * 100_000
    peak["daily_token_quota_m"] = round(daily["tokens_in"] / 1e6 * 1.5, 1)

    # ---- 存储 ----
    storage = {
        "per_job_mb": 90,
        "daily_gb": daily["artifact_gb"],
        "monthly_tb": daily["artifact_gb"] * PROFILE["月工作日"] / 1024,
        "hot_90d_tb": daily["artifact_gb"] * PROFILE["存储热保留_天"] / 1024,
        "peak_factor": 1.5,
        "overhead": 1.2,
    }
    storage["hot_peak_tb"] = storage["hot_90d_tb"] * storage["peak_factor"] * storage["overhead"]
    storage["hot_request_tb"] = 16
    storage["cold_year_tb"] = storage["monthly_tb"] * PROFILE["冷归档_月"] * 0.5
    storage["cold_request_tb"] = 16

    # ---- 节点/并发槽位 ----
    worker = {
        "node_vcpu": 32,
        "node_ram_gb": 128,
        "slot_vcpu_card": 6,
        "slot_vcpu_cpu": 8,
        "slots_per_node_card": 4,
        "slots_per_node_cpu": 3,
        "nodes_card": 3,
        "nodes_cpu": 4,
        "slots_card": 12,
        "slots_cpu": 12,
        "ram_per_slot_card": 8,
        "ram_per_slot_cpu": 12,
    }
    worker["vcpu_card"] = worker["nodes_card"] * worker["node_vcpu"]
    worker["vcpu_cpu"] = worker["nodes_cpu"] * worker["node_vcpu"]
    worker["ram_card"] = worker["nodes_card"] * worker["node_ram_gb"]
    worker["ram_cpu"] = worker["nodes_cpu"] * worker["node_ram_gb"]

    general = {
        "api_nodes": 2, "api_vcpu": 8, "api_ram": 32,
        "db_nodes": 2, "db_vcpu": 8, "db_ram": 32,
        "storage_nodes": 1, "storage_vcpu": 8, "storage_ram": 64,
        "mgmt_nodes": 1, "mgmt_vcpu": 4, "mgmt_ram": 16,
    }
    for card in (True, False):
        suffix = "card" if card else "cpu"
        general[f"total_vcpu_{suffix}"] = (
            general["api_nodes"] * general["api_vcpu"]
            + general["db_nodes"] * general["db_vcpu"]
            + general["storage_nodes"] * general["storage_vcpu"]
            + general["mgmt_nodes"] * general["mgmt_vcpu"]
            + (worker["vcpu_card"] if card else worker["vcpu_cpu"])
        )
        general[f"total_ram_{suffix}"] = (
            general["api_nodes"] * general["api_ram"]
            + general["db_nodes"] * general["db_ram"]
            + general["storage_nodes"] * general["storage_ram"]
            + general["mgmt_nodes"] * general["mgmt_ram"]
            + (worker["ram_card"] if card else worker["ram_cpu"])
        )

    # ---- 成本 ----
    cloud_monthly = (daily["tokens_in"] * 30 / 1e6 * PRICES["cloud_in_per_m"]
                     + daily["tokens_out"] * 30 / 1e6 * PRICES["cloud_out_per_m"])
    cloud_monthly_low = (daily["tokens_in"] * 30 / 1e6 * PRICES["cloud_in_per_m_low"]
                         + daily["tokens_out"] * 30 / 1e6 * PRICES["cloud_out_per_m_low"])
    cloud_monthly_high = (daily["tokens_in"] * 30 / 1e6 * PRICES["cloud_in_per_m_high"]
                          + daily["tokens_out"] * 30 / 1e6 * PRICES["cloud_out_per_m_high"])

    bom_a = _bom(card=True, local_llm=False)
    bom_cpu = _bom(card=False, local_llm=False)
    bom_b = _bom(card=True, local_llm=True)
    opex_a = _monthly_opex(bom_a, cloud_monthly)
    opex_cpu = _monthly_opex(bom_cpu, cloud_monthly)
    opex_b = _monthly_opex(bom_b, 0.0)

    for name, lines, opex in (("A", bom_a, opex_a), ("B", bom_b, opex_b), ("CPU", bom_cpu, opex_cpu)):
        opex["contingency"] = opex["capex"] * 0.10
        opex["capex_with_contingency"] = opex["capex"] * 1.10
        opex["tco_3y"] = opex["capex_with_contingency"] + opex["total_month"] * 36

    # 本地方案盈亏平衡（按 3 年折旧，含一次性 capex 摊薄）
    local_month_full = opex_b["total_month"] + opex_b["capex_with_contingency"] / 36
    break_even_b_tokens_m = (local_month_full / cloud_monthly) * (daily["tokens_in"] + daily["tokens_out"]) * 30 / 1e6

    # ---- 峰值时延 ----
    latency = {
        "A": {"cpu": 507, "card": 456},
        "B": {"cpu": 1063, "card": 957},
        "C": {"cpu": 280, "card": 168},
        "D": {"cpu": 45, "card": 45},
    }
    for k, v in latency.items():
        v["card_min"] = round(v["card"] / 60, 1)
        v["cpu_min"] = round(v["cpu"] / 60, 1)

    # 50 同时提交的最坏排队（按 12 槽、平均 7.5min/波）
    wave_min = 7.5
    extreme = {
        "waves": math.ceil(50 / 12),
        "last_start_min": (math.ceil(50 / 12) - 1) * wave_min,
        "last_finish_min": math.ceil(50 / 12) * wave_min,
    }

    local_llm = {
        "model": "DeepSeek-V4.1-Flash（552B MoE，W8A8 约 552GB）",
        "nodes": 4,
        "cards": 32,
        "replicas": 2,
        "prefill_per_replica": 4000,
        "decode_per_replica": 800,
        "prefill_total": 8000,
        "decode_total": 1600,
        "peak_prefill_util": peak["design_in_tps"] / 8000,
        "break_even_note": "含 36 个月 capex 摊薄后，本地月成本约 17.0 万元",
        "n_plus_1": "2 副本失 1 → 4,000 tok/s（低于 7,000 峰值）；生产 N+1 需第 3 副本（+2 节点）",
        "caveat": "552B W8A8 权重 552GB，单副本 16×64GB=1TB；官方无 910B 吞吐基准，prefill/decode 为估算",
    }

    return {
        "concurrency": CONCURRENCY,
        "profile": PROFILE,
        "jobs": JOBS,
        "daily": daily,
        "peak": peak,
        "storage": storage,
        "worker": worker,
        "general": general,
        "bom": {
            "A": [asdict(x) for x in bom_a],
            "B": [asdict(x) for x in bom_b],
            "CPU": [asdict(x) for x in bom_cpu],
        },
        "bom_meta": {
            "A": {k: round(v, 1) for k, v in opex_a.items()},
            "B": {k: round(v, 1) for k, v in opex_b.items()},
            "CPU": {k: round(v, 1) for k, v in opex_cpu.items()},
        },
        "local_llm": local_llm,
        "cloud": {
            "monthly": round(cloud_monthly),
            "monthly_low": round(cloud_monthly_low),
            "monthly_high": round(cloud_monthly_high),
            "monthly_tokens_m": round((daily["tokens_in"] + daily["tokens_out"]) * 30 / 1e6, 1),
            "break_even_tokens_m": round(break_even_b_tokens_m, 1),
        },
        "latency": latency,
        "extreme": extreme,
        "prices": PRICES,
    }


if __name__ == "__main__":
    m = build()
    print(json.dumps({k: m[k] for k in ("daily", "peak", "storage", "worker", "general", "bom_meta", "cloud")},
                     ensure_ascii=False, indent=2))
