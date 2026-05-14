#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════════════════════════════════════════╗
║                    Hermes MSTAR 实时监控面板                                         ║
║  显示进化状态、健康检查、趋势分析                                                     ║
╚══════════════════════════════════════════════════════════════════════════════════════════════════════╝
"""

import sys
import json
import time
from pathlib import Path
from datetime import datetime, timedelta

sys.path.insert(0, str(Path.home() / ".hermes/mstar"))

def clear_screen():
    import os
    os.system('cls' if os.name == 'nt' else 'clear')

def get_stats():
    """获取系统统计"""
    programs_dir = Path.home() / ".hermes/mstar/registry/programs"
    programs = list(programs_dir.glob("*.json"))
    
    fitness_scores = []
    by_domain = {}
    by_source = {}
    mutants = []
    
    for p in programs:
        try:
            d = json.loads(p.read_text())
            fit = d.get("evolution", {}).get("fitness_score", 0)
            fitness_scores.append(fit)
            
            domain = d.get("schema", {}).get("domain", "unknown")
            by_domain[domain] = by_domain.get(domain, 0) + 1
            
            source = d.get("source_system", "unknown")
            by_source[source] = by_source.get(source, 0) + 1
            
            if "_mut" in d.get("program_id", ""):
                mutants.append(d)
        except:
            pass
    
    avg_fit = sum(fitness_scores) / len(fitness_scores) if fitness_scores else 0
    max_fit = max(fitness_scores) if fitness_scores else 0
    min_fit = min(fitness_scores) if fitness_scores else 0
    
    return {
        "total": len(programs),
        "mutants": len(mutants),
        "avg_fitness": avg_fit,
        "max_fitness": max_fit,
        "min_fitness": min_fit,
        "by_domain": by_domain,
        "by_source": by_source,
    }

def get_health():
    """获取健康检查"""
    from monitoring.health_checker import get_health_checker
    hc = get_health_checker()
    return hc.check_all()

def get_trends():
    """获取趋势分析"""
    from trend_analysis.trend_analyzer import get_trend_analyzer
    ta = get_trend_analyzer()
    return ta.analyze_trends(period_days=7)

def get_evolution_cycles():
    """获取进化周期记录"""
    cycles_file = Path.home() / ".hermes/mstar/evolution_cycles.jsonl"
    if not cycles_file.exists():
        return []
    
    cycles = []
    with open(cycles_file) as f:
        for line in f:
            try:
                cycles.append(json.loads(line))
            except:
                pass
    
    return cycles[-10:]  # 最近10个

def get_logs():
    """获取最近日志"""
    log_file = Path.home() / ".hermes/logs/mstar_evolution.log"
    if not log_file.exists():
        return []
    
    with open(log_file) as f:
        lines = f.readlines()
    
    return lines[-20:]  # 最近20行

def get_snapshots():
    """获取快照"""
    from monitoring.snapshot_manager import get_snapshot_manager
    sm = get_snapshot_manager()
    return sm.list_snapshots()

def draw_bar(value, max_value, width=20):
    """绘制进度条"""
    ratio = value / max_value if max_value > 0 else 0
    filled = int(ratio * width)
    bar = "█" * filled + "░" * (width - filled)
    return f"[{bar}] {value:.1%}"

def format_fitness(f):
    """格式化适应度"""
    if f >= 0.8:
        return f"🟢 {f:.1%}"
    elif f >= 0.5:
        return f"🟡 {f:.1%}"
    else:
        return f"🔴 {f:.1%}"

def render(status="normal"):
    """渲染监控面板"""
    clear_screen()
    
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    
    print("╔══════════════════════════════════════════════════════════════════════════════════════════════════════╗")
    print(f"║                    Hermes MSTAR 实时监控面板                              {now}       ║")
    print("╠══════════════════════════════════════════════════════════════════════════════════════════════════════╣")
    
    # 获取数据
    stats = get_stats()
    health = get_health()
    trends = get_trends()
    snapshots = get_snapshots()
    
    # === 核心指标 ===
    print("║  ┌─────────────────────────────────────────────────────────────────────────────────────────────┐  ║")
    print("║  │  核心指标                                                                                  │  ║")
    print(f"║  │    程序总数:    {stats['total']:>5}                                                      │  ║")
    print(f"║  │    变异体:      {stats['mutants']:>5}  ({stats['mutants']/stats['total']*100:.1f}%)                                                  │  ║")
    print("║  │                                                                                           │  ║")
    
    # 适应度
    print(f"║  │    平均适应度:  {format_fitness(stats['avg_fitness'])}                                                        │  ║")
    print(f"║  │    最高适应度:  {format_fitness(stats['max_fitness'])}                                                        │  ║")
    print(f"║  │    最低适应度:  {format_fitness(stats['min_fitness'])}                                                        │  ║")
    print("║  └─────────────────────────────────────────────────────────────────────────────────────────────┘  ║")
    
    # === 健康检查 ===
    print("║  ┌─────────────────────────────────────────────────────────────────────────────────────────────┐  ║")
    print(f"║  │  健康检查                                      分数: {health.score:.0%}                          │  ║")
    print("║  │                                                                                           │  ║")
    
    for comp in health.components:
        if comp.status == "healthy":
            icon = "✅"
        elif comp.status == "warning":
            icon = "⚠️"
        else:
            icon = "❌"
        
        # 截断消息
        msg = comp.message[:45] if len(comp.message) > 45 else comp.message
        print(f"║  │  {icon} {comp.name:<20s} {msg:<45s} │  ║")
    
    print("║  └─────────────────────────────────────────────────────────────────────────────────────────────┘  ║")
    
    # === 领域分布 ===
    print("║  ┌─────────────────────────────────────────────────────────────────────────────────────────────┐  ║")
    print("║  │  领域分布                                                                                    │  ║")
    print("║  │                                                                                           │  ║")
    
    sorted_domains = sorted(stats["by_domain"].items(), key=lambda x: x[1], reverse=True)
    for domain, count in sorted_domains[:5]:
        bar = "█" * count
        print(f"║  │  {domain:<12s} {count:>3}  {bar:<40s} │  ║")
    
    print("║  └─────────────────────────────────────────────────────────────────────────────────────────────┘  ║")
    
    # === 趋势分析 ===
    print("║  ┌─────────────────────────────────────────────────────────────────────────────────────────────┐  ║")
    print(f"║  │  趋势分析 (7天)                                          质量分数: {trends.quality_score:.0f}/100         │  ║")
    print("║  │                                                                                           │  ║")
    
    if trends.recommendations:
        for rec in trends.recommendations[:3]:
            rec_text = rec[:65] if len(rec) > 65 else rec
            print(f"║  │  💡 {rec_text:<63s} │  ║")
    else:
        print(f"║  │  系统运行正常，无特殊建议                                                             │  ║")
    
    print("║  └─────────────────────────────────────────────────────────────────────────────────────────────┘  ║")
    
    # === 快照 ===
    print("║  ┌─────────────────────────────────────────────────────────────────────────────────────────────┐  ║")
    print(f"║  │  快照历史                                      共 {len(snapshots)} 个快照                          │  ║")
    print("║  │                                                                                           │  ║")
    
    for snap in snapshots[-3:]:
        snap_time = snap.timestamp[:16] if hasattr(snap, 'timestamp') and len(snap.timestamp) > 16 else "N/A"
        print(f"║  │  📦 {snap.snapshot_id:<25s} {snap.program_count:>3} 程序  {snap.avg_fitness:.1%}  {snap_time:<16s} │  ║")
    
    print("║  └─────────────────────────────────────────────────────────────────────────────────────────────┘  ║")
    
    # === 最新日志 ===
    print("║  ┌─────────────────────────────────────────────────────────────────────────────────────────────┐  ║")
    print("║  │  最近日志                                                                                    │  ║")
    print("║  │                                                                                           │  ║")
    
    logs = get_logs()
    for log in logs[-3:]:
        log_text = log.strip()[:70]
        print(f"║  │  {log_text:<70s} │  ║")
    
    print("║  └─────────────────────────────────────────────────────────────────────────────────────────────┘  ║")
    
    print("╠══════════════════════════════════════════════════════════════════════════════════════════════════════╣")
    print("║  按 'q' 退出 | 'r' 刷新 | 'e' 运行进化周期 | 'h' 健康检查                                      ║")
    print("╚══════════════════════════════════════════════════════════════════════════════════════════════════════╝")

def main():
    import os
    import termios
    import tty
    
    # 设置终端
    old_settings = termios.tcgetattr(sys.stdin) if sys.stdin.isatty() else None
    
    try:
        render()
        
        if sys.stdin.isatty():
            tty.setraw(sys.stdin.fileno())
            
            while True:
                key = sys.stdin.read(1)
                
                if key == 'q':
                    break
                elif key == 'r':
                    render()
                elif key == 'e':
                    print("\n 运行进化周期...")
                    from evolution_scheduler import EvolutionScheduler
                    es = EvolutionScheduler()
                    cycle = es.run_cycle()
                    print(f" 完成! 变异: {cycle.mutate_count}, 质量通过: {cycle.quality_pass_count}")
                    time.sleep(1)
                    render()
                elif key == 'h':
                    print("\n 健康检查...")
                    health = get_health()
                    print(f" 分数: {health.score:.0%}")
                    for comp in health.components:
                        print(f"  {comp.name}: {comp.status}")
                    time.sleep(2)
                    render()
                    
    finally:
        if old_settings:
            termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old_settings)
    
    clear_screen()

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--once":
        # 单次输出模式
        render()
    else:
        main()
