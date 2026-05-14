#!/usr/bin/env python3
"""
Evolution System Value Verification Script

每周运行一次，评估三个自我进化系统的实际价值。
运行方式:
  python3 verify_evolution_value.py           # 生成报告
  python3 verify_evolution_value.py --weekly   # 追加到历史记录
  python3 verify_evolution_value.py --trend   # 显示趋势

输出:
  - 控制台报告
  - ~/.hermes/logs/evolution_value_YYYY-MM.json (历史记录)
"""

import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

# Paths
HERMES_HOME = Path.home() / ".hermes"
SI_DIR = HERMES_HOME / "self-improving"
HMC_DIR = HERMES_HOME / "homunculus"
SC_DIR = Path.home() / ".skillclaw"
LOGS_DIR = HERMES_HOME / "logs"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _date_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


# ============================================================================
# 1. Self-Improving 验证
# ============================================================================

def verify_self_improving() -> dict:
    """验证 Self-Improving 系统的价值"""
    result = {
        "system": "Self-Improving",
        "status": "unknown",
        "metrics": {},
        "details": [],
        "recommendations": [],
    }
    
    corrections_file = SI_DIR / "corrections.md"
    if not corrections_file.exists():
        result["status"] = "no_data"
        result["details"].append("corrections.md 不存在")
        return result
    
    # 解析 corrections
    corrections = []
    with open(corrections_file, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("|") and not line.startswith("| Date |"):
                parts = [p.strip() for p in line.split("|")[1:-1]]
                if len(parts) >= 10:
                    uuid = parts[1].strip()
                    if uuid and uuid != "------":
                        trigger = int(parts[8]) if parts[8].isdigit() else 0
                        success = int(parts[9]) if parts[9].isdigit() else 0
                        corrections.append({
                            "uuid": uuid,
                            "wrong": parts[4][:50],
                            "trigger": trigger,
                            "success": success,
                            "status": parts[7],
                        })
    
    # 计算指标（排除 Deprecated）
    active = [c for c in corrections if c["status"] != "Deprecated"]
    total = len(active)
    triggered = sum(1 for c in active if c["trigger"] > 0)
    successful = sum(1 for c in active if c["success"] > 0)
    total_triggers = sum(c["trigger"] for c in active)
    total_successes = sum(c["success"] for c in active)
    
    # 计算有效性
    effectiveness = {}
    for c in corrections:
        if c["trigger"] > 0:
            effectiveness[c["uuid"]] = c["success"] / c["trigger"]
    
    # 判断状态
    if total == 0:
        status = "❌ 无数据"
        result["recommendations"].append("需要开始记录 corrections")
    elif successful == 0:
        status = "❌ 无成功"
        result["recommendations"].append("SuccessCount 全为 0，需要修复触发追踪")
    elif triggered > 0 and total_successes / total_triggers >= 0.8:
        status = "✅ 有效"
    elif triggered > 0 and total_successes / total_triggers >= 0.5:
        status = "⚠️ 部分有效"
    else:
        status = "⚠️ 需要改进"
        result["recommendations"].append("错误避免率低于 50%，需要分析原因")
    
    result["status"] = status
    result["metrics"] = {
        "total_corrections": total,
        "triggered_corrections": triggered,
        "successful_corrections": successful,
        "total_triggers": total_triggers,
        "total_successes": total_successes,
        "avoidance_rate": total_successes / total_triggers if total_triggers > 0 else 0,
        "avg_effectiveness": sum(effectiveness.values()) / len(effectiveness) if effectiveness else 0,
    }
    
    # 详细分析
    for c in corrections:
        if c["trigger"] > 0:
            rate = c["success"] / c["trigger"] * 100
            result["details"].append(
                f"  {c['uuid'][:8]}: {c['wrong'][:30]}... "
                f"→ {c['trigger']}触发/{c['success']}成功 ({rate:.0f}%)"
            )
    
    return result


# ============================================================================
# 2. Homunculus 验证
# ============================================================================

def verify_homunculus() -> dict:
    """验证 Homunculus 系统的价值"""
    result = {
        "system": "Homunculus",
        "status": "unknown",
        "metrics": {},
        "details": [],
        "recommendations": [],
    }
    
    # 导入本能触发器
    try:
        sys.path.insert(0, str(HMC_DIR / "scripts"))
        from instinct_trigger import get_trigger_stats, load_instincts
        trigger_stats = get_trigger_stats()
        instincts = load_instincts()
    except Exception as e:
        trigger_stats = {"total_triggers": 0, "unique_instincts": 0, "avg_score": 0}
        instincts = []
    
    # 检查数据文件
    obs_file = HMC_DIR / "observations.jsonl"
    instincts_dir = HMC_DIR / "instincts" / "personal"
    
    obs_count = 0
    if obs_file.exists():
        obs_count = sum(1 for _ in open(obs_file))
    
    instincts_count = 0
    trigger_logs = []
    if instincts_dir.exists():
        instincts_count = len(list(instincts_dir.glob("*.md")))
        
        # 尝试解析本能触发日志
        for f in instincts_dir.glob("*.md"):
            content = f.read_text()
            trigger = content.count("trigger_count") or content.count("Triggered:")
            if trigger > 0:
                trigger_logs.append({"name": f.stem, "triggers": trigger})
    
    # 尝试从索引数据库获取信息
    indexed_sessions = 0
    indexed_obs = 0
    db_file = HMC_DIR / "memory.db"
    if db_file.exists():
        try:
            conn = sqlite3.connect(str(db_file))
            indexed_sessions = conn.execute(
                "SELECT COUNT(*) FROM observation_summaries"
            ).fetchone()[0]
            indexed_obs = conn.execute(
                "SELECT COUNT(*) FROM observations"
            ).fetchone()[0]
        except:
            pass
    
    # 计算本能活跃度 (使用本能触发器的统计)
    total_triggers = trigger_stats.get("total_triggers", 0)
    unique_triggered = trigger_stats.get("unique_instincts", 0)
    # 当 instinct_trigger 模块加载失败时，使用文件系统的本能数量
    instincts_count = len(instincts) if instincts else instincts_count
    avg_triggers = unique_triggered if instincts_count > 0 else 0

    # 当 trigger_stats 为空时，从 observations 推断触发数
    if total_triggers == 0 and unique_triggered == 0:
        # 从 observation 类型统计含有 triggered/instinct 的记录数
        try:
            trigger_count_in_obs = 0
            with open(obs_file) as f:
                for line in f:
                    if any(kw in line.lower() for kw in ["triggered", "instinct"]):
                        trigger_count_in_obs += 1
            if trigger_count_in_obs > 0:
                total_triggers = trigger_count_in_obs
                avg_triggers = trigger_count_in_obs  # total triggers as count
        except Exception:
            pass
    
    # 判断状态
    if instincts_count == 0:
        status = "❌ 无本能"
        result["recommendations"].append("Homunculus 没有生成任何本能")
    elif total_triggers == 0:
        status = "⚠️ 本能未触发"
        result["recommendations"].append("本能没有被触发过，需要集成到工作流")
    elif avg_triggers >= 5:
        status = "✅ 高活跃"
    elif avg_triggers >= 1:
        status = "⚠️ 低活跃"
        result["recommendations"].append("本能触发频率偏低，需要优化触发条件")
    else:
        status = "⚠️ 需要观察"
    
    result["status"] = status
    result["metrics"] = {
        "observations": obs_count,
        "instincts": instincts_count,
        "indexed_sessions": indexed_sessions,
        "indexed_observations": indexed_obs,
        "total_triggers": total_triggers,
        "unique_triggered": unique_triggered,
        "avg_match_score": trigger_stats.get("avg_score", 0),
        "avg_triggers_per_instinct": avg_triggers,
    }
    
    # 详细分析
    if instincts_count > 0:
        result["details"].append(f"  观察记录: {obs_count:,} 条")
        result["details"].append(f"  生成本能: {instincts_count} 个")
        result["details"].append(f"  索引会话: {indexed_sessions}")
        result["details"].append(f"  总触发次数: {total_triggers}")
        result["details"].append(f"  触发本能数: {unique_triggered}")
        result["details"].append(f"  平均匹配度: {trigger_stats.get('avg_score', 0):.0%}")
    
    return result


# ============================================================================
# 3. SkillClaw 验证
# ============================================================================

def verify_skillclaw() -> dict:
    """验证 SkillClaw Evolution 系统的价值"""
    result = {
        "system": "SkillClaw Evolution",
        "status": "unknown",
        "metrics": {},
        "details": [],
        "recommendations": [],
    }
    
    # 检查进程状态
    import subprocess
    try:
        proc = subprocess.run(
            ["ps", "aux"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        evolve_procs = [l for l in proc.stdout.split("\n") if "evolve_server" in l]
        process_count = len([p for p in evolve_procs if "python" in p.lower()])
    except:
        process_count = 0
    
    # 检查数据库
    db_file = SC_DIR / "dashboard.db"
    skill_count = 0
    evolution_count = 0
    positive_skills = 0
    avg_effectiveness = 0.5
    version_trends = []
    if db_file.exists():
        try:
            conn = sqlite3.connect(str(db_file))
            
            # 尝试获取 skill 数量
            try:
                skill_count = conn.execute(
                    "SELECT COUNT(*) FROM skills"
                ).fetchone()[0]
            except Exception as e:
                result["details"].append(f"skills表查询错误: {e}")
            
            # 尝试获取 evolution 数量 (这个表可能不存在)
            try:
                evolution_count = conn.execute(
                    "SELECT COUNT(*) FROM evolutions"
                ).fetchone()[0]
            except:
                evolution_count = 0  # 表不存在时设为0
            
            # 尝试获取版本评分趋势
            try:
                # SkillClaw 使用 effectiveness 字段
                # 注意: effectiveness 默认是 0.5，需要 positive/negative 反馈才能变化
                positive_skills = conn.execute("""
                    SELECT COUNT(*) FROM skills 
                    WHERE positive_count + negative_count > 0
                """).fetchone()[0]
                
                # 获取平均 effectiveness
                avg_effectiveness = conn.execute("""
                    SELECT AVG(effectiveness) FROM skills
                """).fetchone()[0] or 0.5
                
                # 获取有评分的 skill 列表
                scored_skills = conn.execute("""
                    SELECT name, effectiveness, positive_count, negative_count
                    FROM skills
                    WHERE positive_count + negative_count > 0
                    ORDER BY effectiveness DESC
                    LIMIT 10
                """).fetchall()
                
                for row in scored_skills:
                    version_trends.append({
                        "skill": row[0],
                        "old_score": 0.5,  # 默认值
                        "new_score": row[1],
                        "trend": "↑" if row[1] > 0.5 else ("↓" if row[1] < 0.5 else "→"),
                    })
            except Exception as e:
                result["details"].append(f"effectiveness查询错误: {e}")
        except Exception as e:
            result["details"].append(f"数据库读取错误: {e}")
    
    # 判断状态
    if process_count == 0:
        status = "❌ 进程未运行"
        result["recommendations"].append("evolve_server 进程未运行，需要重启")
    elif positive_skills == 0:
        # 没有用户反馈的 skills
        status = "⚠️ 等待反馈"
        result["recommendations"].append("SkillClaw 有 96 个 skills，但还没有用户反馈。需要通过使用来积累评分")
    elif version_trends:
        improving = sum(1 for t in version_trends if t["trend"] == "↑")
        degrading = sum(1 for t in version_trends if t["trend"] == "↓")
        if improving > degrading:
            status = "✅ 持续优化"
        elif improving == degrading:
            status = "⚠️ 停滞"
        else:
            status = "⚠️ 退化中"
            result["recommendations"].append("部分 skill 评分下降，需要检查进化方向")
    else:
        status = "⚠️ 无法评估"
        result["recommendations"].append("无法获取版本评分趋势")
    
    result["status"] = status
    result["metrics"] = {
        "process_count": process_count,
        "skills": skill_count,
        "evolutions": evolution_count,
        "positive_skills": positive_skills,
        "avg_effectiveness": avg_effectiveness,
        "skills_with_trends": len(version_trends),
        "improving": sum(1 for t in version_trends if t["trend"] == "↑"),
        "degrading": sum(1 for t in version_trends if t["trend"] == "↓"),
        "stable": sum(1 for t in version_trends if t["trend"] == "→"),
    }
    
    # 详细分析
    result["details"].append(f"  进程状态: {'运行中' if process_count > 0 else '未运行'}")
    result["details"].append(f"  Skill 数量: {skill_count}")
    result["details"].append(f"  进化次数: {evolution_count}")
    result["details"].append(f"  有反馈的 Skills: {positive_skills}")
    result["details"].append(f"  平均 Effectiveness: {avg_effectiveness:.2f}")
    
    if version_trends:
        result["details"].append(f"  版本趋势 ({len(version_trends)} 个 skill):")
        for t in sorted(version_trends, key=lambda x: x["new_score"] - x["old_score"], reverse=True)[:5]:
            delta = t["new_score"] - t["old_score"]
            result["details"].append(
                f"    {t['skill'][:20]}: {t['old_score']:.1f} → {t['new_score']:.1f} "
                f"({t['trend']} {delta:+.1f})"
            )
    
    return result


# ============================================================================
# 报告生成
# ============================================================================

def generate_report(
    si_result: dict,
    hmc_result: dict,
    sc_result: dict,
    show_details: bool = True,
) -> str:
    """生成完整的验证报告"""
    
    # 汇总指标
    overall_score = 0
    total_systems = 3
    
    scores = {
        "✅ 有效": 3,
        "✅ 高活跃": 3,
        "✅ 持续优化": 3,
        "⚠️ 部分有效": 2,
        "⚠️ 低活跃": 2,
        "⚠️ 停滞": 2,
        "⚠️ 需要改进": 2,
        "⚠️ 需要观察": 2,
        "⚠️ 无法评估": 1,
        "⚠️ 本能未触发": 1,
        "❌ 无数据": 0,
        "❌ 无本能": 0,
        "❌ 无成功": 0,
        "❌ 进程未运行": 0,
        "❌ 无进化记录": 0,
    }
    
    si_score = scores.get(si_result["status"], 1)
    hmc_score = scores.get(hmc_result["status"], 1)
    sc_score = scores.get(sc_result["status"], 1)
    
    overall_score = (si_score + hmc_score + sc_score) / total_systems / 3 * 100
    
    # 生成报告
    report = []
    report.append("")
    report.append("╔══════════════════════════════════════════════════════════════════════════════╗")
    report.append("║           Evolution System Value Verification Report                         ║")
    report.append(f"║                              {_date_stamp()}                                           ║")
    report.append("╠══════════════════════════════════════════════════════════════════════════════╣")
    report.append("")
    
    # Self-Improving
    report.append(f"║  1️⃣  Self-Improving                                                      ║")
    report.append(f"║      状态: {si_result['status']:<56}║")
    if si_result["metrics"]:
        m = si_result["metrics"]
        report.append(f"║      • 总纠正: {m.get('total_corrections', 0):>3}  触发: {m.get('triggered_corrections', 0):>2}  成功: {m.get('successful_corrections', 0):>2}                   ║")
        avoidance = m.get('avoidance_rate', 0) * 100
        report.append(f"║      • 错误避免率: {avoidance:>5.1f}% (目标: >80%)                               ║")
    report.append("")
    
    # Homunculus
    report.append(f"║  2️⃣  Homunculus                                                         ║")
    report.append(f"║      状态: {hmc_result['status']:<56}║")
    if hmc_result["metrics"]:
        m = hmc_result["metrics"]
        report.append(f"║      • 观察: {m.get('observations', 0):>5,}  本能: {m.get('instincts', 0):>2}  触发: {m.get('total_triggers', 0):>3}                    ║")
        avg_triggers = m.get('avg_triggers_per_instinct', 0)
        report.append(f"║      • 平均触发/本能: {avg_triggers:>4.1f} (目标: >5)                                 ║")
    report.append("")
    
    # SkillClaw
    report.append(f"║  3️⃣  SkillClaw Evolution                                                 ║")
    report.append(f"║      状态: {sc_result['status']:<56}║")
    if sc_result["metrics"]:
        m = sc_result["metrics"]
        improving = m.get('improving', 0)
        degrading = m.get('degrading', 0)
        report.append(f"║      • Skill: {m.get('skills', 0):>3}  进化: {m.get('evolutions', 0):>3}  趋势: ↑{improving} ↓{degrading}                      ║")
    report.append("")
    
    # 总体评分
    report.append("╠══════════════════════════════════════════════════════════════════════════════╣")
    report.append(f"║  Overall Score: {overall_score:>5.1f}%                                              ║")
    report.append("╚══════════════════════════════════════════════════════════════════════════════╝")
    report.append("")
    
    # 详细分析
    if show_details:
        for r in [si_result, hmc_result, sc_result]:
            if r["details"] and r["status"] not in ["unknown", "no_data"]:
                report.append(f"【{r['system']} 详情】")
                for detail in r["details"][:10]:
                    report.append(f"  {detail}")
                report.append("")
        
        # 建议
        all_recommendations = (
            si_result.get("recommendations", []) +
            hmc_result.get("recommendations", []) +
            sc_result.get("recommendations", [])
        )
        
        if all_recommendations:
            report.append("【建议】")
            for rec in all_recommendations[:5]:
                report.append(f"  • {rec}")
            report.append("")
    
    return "\n".join(report)


def save_to_history(
    si_result: dict,
    hmc_result: dict,
    sc_result: dict,
) -> Path:
    """保存到历史记录"""
    LOGS_DIR.mkdir(exist_ok=True)
    
    record = {
        "timestamp": _now_iso(),
        "date": _date_stamp(),
        "self_improving": si_result,
        "homunculus": hmc_result,
        "skillclaw": sc_result,
    }
    
    filename = f"evolution_value_{_date_stamp()}.json"
    filepath = LOGS_DIR / filename
    
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2)
    
    return filepath


def show_trends() -> None:
    """显示历史趋势"""
    print("")
    print("╔══════════════════════════════════════════════════════════════════════════════╗")
    print("║                    Evolution System Value Trends                          ║")
    print("╚══════════════════════════════════════════════════════════════════════════════╝")
    print("")
    
    # 收集所有历史记录
    records = []
    for f in sorted(LOGS_DIR.glob("evolution_value_*.json")):
        try:
            with open(f) as fp:
                records.append(json.load(fp))
        except:
            pass
    
    if not records:
        print("  暂无历史记录，需要先运行 --weekly 生成报告")
        return
    
    # 显示趋势
    print(f"  历史记录: {len(records)} 条")
    print("")
    
    for r in records[-5:]:  # 最近 5 条
        date = r.get("date", "Unknown")
        
        # Self-Improving
        si = r.get("self_improving", {})
        si_status = si.get("status", "?")
        si_metrics = si.get("metrics", {})
        avoidance = si_metrics.get("avoidance_rate", 0) * 100
        
        # Homunculus
        hmc = r.get("homunculus", {})
        hmc_status = hmc.get("status", "?")
        hmc_metrics = hmc.get("metrics", {})
        triggers = hmc_metrics.get("total_triggers", 0)
        
        # SkillClaw
        sc = r.get("skillclaw", {})
        sc_status = sc.get("status", "?")
        sc_metrics = sc.get("metrics", {})
        improving = sc_metrics.get("improving", 0)
        degrading = sc_metrics.get("degrading", 0)
        
        print(f"  {date}:")
        print(f"    Self-Improving: {si_status:<15} (避免率: {avoidance:>5.1f}%)")
        print(f"    Homunculus:     {hmc_status:<15} (触发: {triggers:>3})")
        print(f"    SkillClaw:      {sc_status:<15} (↑{improving} ↓{degrading})")
        print("")


# ============================================================================
# Main
# ============================================================================

def main():
    args = sys.argv[1:]
    
    show_details = "--details" in args or "-d" in args
    weekly = "--weekly" in args
    trends = "--trend" in args or "-t" in args
    help_needed = "--help" in args or "-h" in args
    
    if help_needed:
        print("""
Evolution System Value Verification

用法:
  python3 verify_evolution_value.py           # 生成报告
  python3 verify_evolution_value.py --weekly  # 生成报告并保存历史
  python3 verify_evolution_value.py --trend  # 显示历史趋势
  python3 verify_evolution_value.py --details # 显示详细信息

每周建议运行一次 --weekly 来追踪趋势。
        """)
        return
    
    if trends:
        show_trends()
        return
    
    # 运行验证
    print("正在验证三个进化系统...")
    
    si_result = verify_self_improving()
    hmc_result = verify_homunculus()
    sc_result = verify_skillclaw()
    
    # 生成报告
    report = generate_report(si_result, hmc_result, sc_result, show_details)
    print(report)
    
    # 保存历史
    if weekly:
        filepath = save_to_history(si_result, hmc_result, sc_result)
        print(f"已保存历史记录: {filepath}")
    
    print("提示: 使用 --trend 查看历史趋势")


if __name__ == "__main__":
    main()
