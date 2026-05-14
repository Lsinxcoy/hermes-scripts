#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════════════════════════════════════════════════╗
║                          Hermes MSTAR Dashboard                                   ║
║                                                                                  ║
║  实时监控面板 - 显示 MSTAR 系统状态                                              ║
╚══════════════════════════════════════════════════════════════════════════════════════════════════════════════╝
"""

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any


def load_jsonl(filepath: Path) -> list[dict]:
    """加载 JSONL 文件"""
    if not filepath.exists():
        return []
    
    data = []
    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                data.append(json.loads(line))
    return data


def load_json(filepath: Path) -> dict:
    """加载 JSON 文件"""
    if not filepath.exists():
        return {}
    return json.loads(filepath.read_text())


def get_registry_stats() -> dict:
    """获取注册表统计"""
    programs_dir = Path.home() / ".hermes/mstar/registry/programs"
    
    if not programs_dir.exists():
        return {"count": 0, "avg_fitness": 0, "best_fitness": 0}
    
    programs = list(programs_dir.glob("*.json"))
    
    fitness_scores = []
    domains = {}
    
    for p in programs:
        try:
            data = json.loads(p.read_text())
            fitness = data.get("evolution", {}).get("fitness_score", 0)
            fitness_scores.append(fitness)
            
            domain = data.get("schema", {}).get("domain", "unknown")
            domains[domain] = domains.get(domain, 0) + 1
        except Exception:
            pass
    
    return {
        "count": len(programs),
        "avg_fitness": sum(fitness_scores) / len(fitness_scores) if fitness_scores else 0,
        "best_fitness": max(fitness_scores) if fitness_scores else 0,
        "domains": domains,
    }


def get_evolution_stats() -> dict:
    """获取进化统计"""
    cycles_file = Path.home() / ".hermes/mstar/evolution_cycles.jsonl"
    cycles = load_jsonl(cycles_file)
    
    if not cycles:
        return {
            "total_cycles": 0,
            "avg_mutations": 0,
            "avg_fitness_delta": 0,
        }
    
    recent = cycles[-10:]
    
    return {
        "total_cycles": len(cycles),
        "avg_mutations": sum(c.get("mutate_count", 0) for c in recent) / len(recent),
        "avg_fitness": sum(c.get("best_fitness", 0) for c in recent) / len(recent),
        "last_cycle": cycles[-1].get("timestamp", "") if cycles else "",
    }


def get_classification_stats() -> dict:
    """获取分类统计"""
    history_file = Path.home() / ".hermes/mstar/task_classifier/classification_history.jsonl"
    history = load_jsonl(history_file)
    
    by_type = {}
    for entry in history:
        tt = entry.get("task_type", "unknown")
        by_type[tt] = by_type.get(tt, 0) + 1
    
    return {
        "total": len(history),
        "by_type": by_type,
    }


def get_routing_stats() -> dict:
    """获取路由统计"""
    history_file = Path.home() / ".hermes/mstar/memory_router/route_history.jsonl"
    history = load_jsonl(history_file)
    
    scores = [e.get("score", 0) for e in history]
    
    return {
        "total": len(history),
        "avg_score": sum(scores) / len(scores) if scores else 0,
    }


def get_snapshots() -> list[dict]:
    """获取快照列表"""
    index_file = Path.home() / ".hermes/mstar/snapshots/snapshot_index.json"
    data = load_json(index_file)
    
    return data.get("snapshots", [])[-5:]  # 最近 5 个


def get_mutation_stats() -> dict:
    """获取变异统计"""
    mutations_file = Path.home() / ".hermes/mstar/mutator/mutations.jsonl"
    mutations = load_jsonl(mutations_file)
    
    by_type = {}
    successful = sum(1 for m in mutations if m.get("success"))
    
    for m in mutations:
        mt = m.get("mutation_type", "unknown")
        by_type[mt] = by_type.get(mt, 0) + 1
    
    return {
        "total": len(mutations),
        "successful": successful,
        "success_rate": successful / len(mutations) if mutations else 0,
        "by_type": by_type,
    }


def render_dashboard():
    """渲染仪表板"""
    # 收集数据
    registry = get_registry_stats()
    evolution = get_evolution_stats()
    classification = get_classification_stats()
    routing = get_routing_stats()
    snapshots = get_snapshots()
    mutations = get_mutation_stats()
    
    # 渲染
    print()
    print("╔══════════════════════════════════════════════════════════════════════════════════════╗")
    print("║                    Hermes MSTAR Dashboard                                           ║")
    print("║                    基于 arxiv:2604.11811 MSTAR                                      ║")
    print("╠══════════════════════════════════════════════════════════════════════════════════════╣")
    print(f"║  更新: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}                                                      ║")
    print("╚══════════════════════════════════════════════════════════════════════════════════════╝")
    print()
    
    # 1. 系统概览
    print("┌───────────────────────────────────────────────────────────────────────────────────────┐")
    print("│  系统概览                                                                          │")
    print("├───────────────────────────────────────────────────────────────────────────────────────┤")
    
    # 健康状态
    health_file = Path.home() / ".hermes/mstar/monitoring/health_history.jsonl"
    health_data = load_jsonl(health_file)
    if health_data:
        latest_health = health_data[-1]
        status = latest_health.get("overall_status", "unknown")
        score = latest_health.get("score", 0)
        
        status_icon = "✅" if status == "healthy" else "⚠️" if status == "degraded" else "❌"
        print(f"│  状态: {status_icon} {status.upper()} (score: {score:.1%})                                              │")
    else:
        print(f"│  状态: ⚠️ 未检查                                                                   │")
    
    print("│                                                                                       │")
    
    # 关键指标
    print(f"│  核心指标:                                                                         │")
    print(f"│    • 程序数量: {registry['count']:>3} 个        平均适应度: {registry['avg_fitness']:>5.1%}                           │")
    print(f"│    • 进化周期: {evolution['total_cycles']:>3} 次     变异次数: {mutations['total']:>3} 次                             │")
    print(f"│    • 任务分类: {classification['total']:>3} 次      路由次数: {routing['total']:>3} 次                              │")
    print("└───────────────────────────────────────────────────────────────────────────────────────┘")
    print()
    
    # 2. 程序池
    print("┌───────────────────────────────────────────────────────────────────────────────────────┐")
    print("│  程序池 (Registry)                                                                  │")
    print("├───────────────────────────────────────────────────────────────────────────────────────┤")
    print(f"│  总计: {registry['count']} 个程序  |  平均适应度: {registry['avg_fitness']:.1%}  |  最高: {registry['best_fitness']:.1%}               │")
    print("│                                                                                       │")
    print("│  领域分布:                                                                          │")
    
    domains = registry.get("domains", {})
    domain_str = "  ".join([f"{k}: {v}" for k, v in sorted(domains.items(), key=lambda x: x[1], reverse=True)[:8]])
    print(f"│    {domain_str:<70} │")
    print("└───────────────────────────────────────────────────────────────────────────────────────┘")
    print()
    
    # 3. 进化引擎
    print("┌───────────────────────────────────────────────────────────────────────────────────────┐")
    print("│  进化引擎 (Evolution Engine)                                                         │")
    print("├───────────────────────────────────────────────────────────────────────────────────────┤")
    print(f"│  总周期数: {evolution['total_cycles']}  |  平均变异/周期: {evolution['avg_mutations']:.1f}  |  适应度变化: {evolution.get('avg_fitness_delta', 0):+.1%}    │")
    print("│                                                                                       │")
    
    # 变异类型分布
    if mutations.get("by_type"):
        mut_types = mutations["by_type"]
        mut_str = "  ".join([f"{k.split('_')[-1]}: {v}" for k, v in sorted(mut_types.items(), key=lambda x: x[1], reverse=True)[:5]])
        print(f"│  变异类型: {mut_str:<55} │")
    
    print(f"│  成功率: {mutations['success_rate']:.1%}  ({mutations['successful']}/{mutations['total']} 成功)                            │")
    
    if evolution.get("last_cycle"):
        last = evolution["last_cycle"][:19]
        print(f"│  最近周期: {last}                                                        │")
    
    print("└───────────────────────────────────────────────────────────────────────────────────────┘")
    print()
    
    # 4. 任务分类
    print("┌───────────────────────────────────────────────────────────────────────────────────────┐")
    print("│  任务分类 (Task Classification)                                                      │")
    print("├───────────────────────────────────────────────────────────────────────────────────────┤")
    print(f"│  总分类数: {classification['total']}  |  路由平均分: {routing['avg_score']:.1%}                                  │")
    print("│                                                                                       │")
    
    if classification.get("by_type"):
        types = classification["by_type"]
        max_type = max(types.items(), key=lambda x: x[1])
        print(f"│  最常见任务: {max_type[0]} ({max_type[1]} 次)                                                  │")
        
        type_str = "  ".join([f"{k}: {v}" for k, v in sorted(types.items(), key=lambda x: x[1], reverse=True)[:5]])
        print(f"│  分布: {type_str:<60} │")
    
    print("└───────────────────────────────────────────────────────────────────────────────────────┘")
    print()
    
    # 5. 快照
    print("┌───────────────────────────────────────────────────────────────────────────────────────┐")
    print("│  版本快照 (Snapshots)                                                                 │")
    print("├───────────────────────────────────────────────────────────────────────────────────────┤")
    
    if snapshots:
        for s in reversed(snapshots):
            ts = s.get("timestamp", "")[:19]
            desc = s.get("description", "Snapshot")[:30]
            programs = s.get("program_count", 0)
            fitness = s.get("avg_fitness", 0)
            print(f"│  {ts}  |  {programs:>3} programs  |  fitness: {fitness:.1%}  |  {desc:<30} │")
    else:
        print("│  暂无快照                                                                          │")
    
    print("└───────────────────────────────────────────────────────────────────────────────────────┘")
    print()
    
    # 6. 快速操作
    print("┌───────────────────────────────────────────────────────────────────────────────────────┐")
    print("│  快速操作                                                                           │")
    print("├───────────────────────────────────────────────────────────────────────────────────────┤")
    print("│  mstar create-snapshot  - 创建快照                                                    │")
    print("│  mstar rollback <id>   - 回滚到快照                                                  │")
    print("│  mstar health          - 运行健康检查                                                │")
    print("│  mstar evolve          - 运行进化周期                                                │")
    print("│  mstar stats           - 显示详细统计                                                │")
    print("└───────────────────────────────────────────────────────────────────────────────────────┘")
    print()


def main():
    if len(sys.argv) > 1:
        cmd = sys.argv[1]
        
        if cmd == "create-snapshot":
            from monitoring import create_snapshot
            snap = create_snapshot("Manual snapshot")
            print(f"✅ Created snapshot: {snap.snapshot_id}")
            print(f"   Programs: {snap.program_count}, Fitness: {snap.avg_fitness:.1%}")
        
        elif cmd == "rollback":
            if len(sys.argv) < 3:
                print("Usage: mstar rollback <snapshot_id>")
                sys.exit(1)
            from monitoring import rollback
            result = rollback(sys.argv[2])
            if result.success:
                print(f"✅ Rollback successful: {result.programs_restored} programs restored")
            else:
                print(f"❌ Rollback failed: {result.errors}")
        
        elif cmd == "health":
            from monitoring import check_health
            health = check_health()
            print(f"Overall: {health.overall_status} (score: {health.score:.1%})")
            for c in health.components:
                icon = "✅" if c.status == "healthy" else "⚠️" if c.status == "warning" else "❌"
                print(f"  {icon} {c.name}: {c.message}")
        
        elif cmd == "evolve":
            from evolution_scheduler import run_evolution_cycle
            cycle = run_evolution_cycle()
            print(f"✅ Evolution cycle complete")
            print(f"   Mutations: {cycle.mutate_count}, Quality passed: {cycle.quality_pass_count}")
            print(f"   Best fitness: {cycle.best_fitness:.1%}")
        
        elif cmd == "stats":
            # 详细统计
            registry = get_registry_stats()
            evolution = get_evolution_stats()
            mutations = get_mutation_stats()
            classification = get_classification_stats()
            
            print()
            print("═══════════════════════════════════════════════════════")
            print("  MSTAR 详细统计")
            print("═══════════════════════════════════════════════════════")
            print()
            print(f"Registry:")
            print(f"  Total programs: {registry['count']}")
            print(f"  Avg fitness: {registry['avg_fitness']:.1%}")
            print(f"  Best fitness: {registry['best_fitness']:.1%}")
            print()
            print(f"Evolution:")
            print(f"  Total cycles: {evolution['total_cycles']}")
            print(f"  Avg mutations/cycle: {evolution['avg_mutations']:.1f}")
            print()
            print(f"Mutations:")
            print(f"  Total: {mutations['total']}")
            print(f"  Success rate: {mutations['success_rate']:.1%}")
            print()
            print(f"Classification:")
            print(f"  Total: {classification['total']}")
            print()
        
        else:
            print(f"Unknown command: {cmd}")
            print("Use: create-snapshot | rollback | health | evolve | stats")
    
    else:
        render_dashboard()


if __name__ == "__main__":
    main()
