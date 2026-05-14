#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════════════════════════════════════════╗
║                    Hermes MSTAR CLI                                              ║
║  MSTAR 命令行交互工具                                                            ║
╚══════════════════════════════════════════════════════════════════════════════════════════════════════╝
"""

import sys
import json
from pathlib import Path

sys.path.insert(0, str(Path.home() / ".hermes/mstar"))

def cmd_status():
    """显示状态"""
    from evolution_scheduler import EvolutionScheduler
    from monitoring.health_checker import get_health_checker
    
    es = EvolutionScheduler()
    hc = get_health_checker()
    health = hc.check_all()
    
    programs_dir = Path.home() / ".hermes/mstar/registry/programs"
    programs = list(programs_dir.glob("*.json"))
    
    fitness = []
    for p in programs:
        try:
            d = json.loads(p.read_text())
            fitness.append(d.get("evolution", {}).get("fitness_score", 0))
        except:
            pass
    
    avg_fit = sum(fitness) / len(fitness) if fitness else 0
    mutants = len([p for p in programs if "_mut" in p.name])
    
    print(f"""
╔══════════════════════════════════════════════════════════════════════════╗
║                          MSTAR 状态                                    ║
╠══════════════════════════════════════════════════════════════════════════╣
║  程序总数:    {len(programs):>5}                                                    ║
║  变异体:      {mutants:>5}  ({mutants/len(programs)*100:.1f}%)                                         ║
║  平均适应度:  {avg_fit:.1%}                                                      ║
║  最高适应度:  {max(fitness):.1%}                                                     ║
║  进化代数:    {es.population.generation:>5}                                                    ║
║  健康分数:    {health.score:.0%}                                                      ║
╚══════════════════════════════════════════════════════════════════════════╝
""")

def cmd_health():
    """健康检查"""
    from monitoring.health_checker import get_health_checker
    
    hc = get_health_checker()
    health = hc.check_all()
    
    print(f"""
╔══════════════════════════════════════════════════════════════════════════╗
║                          MSTAR 健康检查                                 ║
╠══════════════════════════════════════════════════════════════════════════╣
║  总分: {health.score:.0%}                                                           ║
╠══════════════════════════════════════════════════════════════════════════╣""")
    
    for comp in health.components:
        icon = "✅" if comp.status == "healthy" else "⚠️" if comp.status == "warning" else "❌"
        print(f"║  {icon} {comp.name:<20s} {comp.message:<45s}  ║")
    
    print("╚══════════════════════════════════════════════════════════════════════════╝")

def cmd_evolve():
    """运行进化"""
    from evolution_scheduler import EvolutionScheduler
    from monitoring.snapshot_manager import get_snapshot_manager
    
    print("运行进化周期...")
    
    sm = get_snapshot_manager()
    snap_before = sm.create_snapshot("Manual evolution - before")
    
    es = EvolutionScheduler()
    cycle = es.run_cycle()
    
    snap_after = sm.create_snapshot("Manual evolution - after")
    
    fitness_delta = snap_after.avg_fitness - snap_before.avg_fitness
    program_delta = snap_after.program_count - snap_before.program_count
    
    print(f"""
╔══════════════════════════════════════════════════════════════════════════╗
║                          进化完成                                      ║
╠══════════════════════════════════════════════════════════════════════════╣
║  周期 ID:      {cycle.cycle_id}                                          ║
║  评估数:       {cycle.evaluate_count}                                                    ║
║  变异数:       {cycle.mutate_count}                                                    ║
║  质量通过:     {cycle.quality_pass_count}/{cycle.mutate_count}                                                     ║
║  最佳适应度:   {cycle.best_fitness:.1%}                                                     ║
╠══════════════════════════════════════════════════════════════════════════╣
║  程序变化:     +{program_delta} ({snap_before.program_count} → {snap_after.program_count})                                       ║
║  适应度变化:   {fitness_delta:+.1%} ({snap_before.avg_fitness:.1%} → {snap_after.avg_fitness:.1%})                              ║
╚══════════════════════════════════════════════════════════════════════════╝
""")

def cmd_monitor():
    """打开监控面板"""
    import subprocess
    script = Path.home() / ".hermes/scripts/mstar_monitor.py"
    subprocess.run([sys.executable, str(script)])

def cmd_snapshot_list():
    """列出快照"""
    from monitoring.snapshot_manager import get_snapshot_manager
    
    sm = get_snapshot_manager()
    snaps = sm.list_snapshots()
    
    print(f"""
╔══════════════════════════════════════════════════════════════════════════╗
║                          快照列表                                        ║
╠══════════════════════════════════════════════════════════════════════════╣""")
    
    for snap in snaps:
        print(f"║  📦 {snap.snapshot_id:<30s} {snap.program_count:>3} 程序  {snap.avg_fitness:.1%}  {snap.timestamp[:16]}  ║")
    
    print("╚══════════════════════════════════════════════════════════════════════════╝")

def cmd_snapshot_create(desc=""):
    """创建快照"""
    from monitoring.snapshot_manager import get_snapshot_manager
    
    desc = desc or f"Manual snapshot"
    sm = get_snapshot_manager()
    snap = sm.create_snapshot(desc)
    
    print(f"✅ 快照已创建: {snap.snapshot_id}")
    print(f"   程序数: {snap.program_count}")
    print(f"   平均适应度: {snap.avg_fitness:.1%}")

def cmd_rollback(snapshot_id):
    """回滚"""
    from monitoring.snapshot_manager import get_snapshot_manager
    
    sm = get_snapshot_manager()
    result = sm.rollback(snapshot_id)
    
    print(f"""
╔══════════════════════════════════════════════════════════════════════════╗
║                          回滚结果                                        ║
╠══════════════════════════════════════════════════════════════════════════╣
║  快照 ID:     {result.snapshot_id}                                              ║
║  成功:       {"是" if result.success else "否"}                                                        ║
║  回滚程序:    {result.programs_restored}                                                    ║
║  消息:       {result.message:<45s}  ║
╚══════════════════════════════════════════════════════════════════════════╝
""")

def cmd_query(keyword):
    """查询记忆程序"""
    programs_dir = Path.home() / ".hermes/mstar/registry/programs"
    programs = list(programs_dir.glob("*.json"))
    
    results = []
    for p in programs:
        try:
            d = json.loads(p.read_text())
            name = d.get("schema", {}).get("name", "")
            domain = d.get("schema", {}).get("domain", "")
            keywords = d.get("instructions", {}).get("trigger_keywords", [])
            
            # 搜索
            if (keyword.lower() in name.lower() or 
                keyword.lower() in domain.lower() or
                any(keyword.lower() in kw.lower() for kw in keywords)):
                results.append({
                    "id": d.get("program_id"),
                    "name": name,
                    "domain": domain,
                    "fitness": d.get("evolution", {}).get("fitness_score", 0),
                    "keywords": keywords,
                })
        except:
            pass
    
    if results:
        print(f"""
╔══════════════════════════════════════════════════════════════════════════╗
║                          查询结果 ({len(results)} 个)                                  ║
╠══════════════════════════════════════════════════════════════════════════╣""")
        for r in results[:10]:
            print(f"║  📦 {r['id']:<40s} {r['domain']:<10s} {r['fitness']:.1%}   ║")
        print("╚══════════════════════════════════════════════════════════════════════════╝")
    else:
        print(f"❌ 未找到包含 '{keyword}' 的记忆程序")

def cmd_classify(query):
    """分类任务"""
    from task_classifier.task_classifier import TaskClassifier
    
    tc = TaskClassifier()
    profile = tc.classify(query)
    
    print(f"""
╔══════════════════════════════════════════════════════════════════════════╗
║                          任务分类                                       ║
╠══════════════════════════════════════════════════════════════════════════╣
║  查询:       {query:<45s}  ║
║  类型:       {profile.task_type.value:<45s}  ║
║  置信度:     {profile.confidence:.1%}                                                      ║
╚══════════════════════════════════════════════════════════════════════════╝
""")

def cmd_help():
    """显示帮助"""
    print("""
╔══════════════════════════════════════════════════════════════════════════╗
║                    Hermes MSTAR CLI                                    ║
╠══════════════════════════════════════════════════════════════════════════╣
║                                                                          ║
║  使用方法: mstar <命令> [参数]                                           ║
║                                                                          ║
║  命令:                                                                     ║
║    status              显示 MSTAR 状态                                   ║
║    health             健康检查                                          ║
║    evolve             运行进化周期                                       ║
║    monitor            打开监控面板                                       ║
║                                                                          ║
║    snapshot-list      列出快照                                          ║
║    snapshot-create    创建快照                                          ║
║    rollback <id>      回滚到指定快照                                    ║
║                                                                          ║
║    query <keyword>    查询记忆程序                                      ║
║    classify <query>   分类任务                                          ║
║                                                                          ║
║    help               显示帮助                                          ║
║                                                                          ║
╚══════════════════════════════════════════════════════════════════════════╝
""")

def main():
    if len(sys.argv) < 2:
        cmd_help()
        sys.exit(1)
    
    cmd = sys.argv[1].lower()
    args = sys.argv[2:]
    
    commands = {
        "status": cmd_status,
        "health": cmd_health,
        "evolve": cmd_evolve,
        "monitor": cmd_monitor,
        "snapshot-list": cmd_snapshot_list,
        "snapshot-list": cmd_snapshot_list,
        "snapshot-create": lambda: cmd_snapshot_create(" ".join(args)),
        "rollback": lambda: cmd_rollback(args[0] if args else ""),
        "query": lambda: cmd_query(args[0] if args else ""),
        "classify": lambda: cmd_classify(" ".join(args)),
        "help": cmd_help,
        "--help": cmd_help,
        "-h": cmd_help,
    }
    
    if cmd in commands:
        commands[cmd]()
    else:
        print(f"❌ 未知命令: {cmd}")
        print("   使用 'mstar help' 查看帮助")
        sys.exit(1)

if __name__ == "__main__":
    main()
