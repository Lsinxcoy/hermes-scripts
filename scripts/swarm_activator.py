#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════╗
║  Swarm Orchestrator — Hermes 系统自维护 DAG                      ║
║  使用 swarm-orchestrator 管理 Hermes 的自维护任务：               ║
║  Wave 1: 收集系统状态（DB健康、session数、skill状态）              ║
║  Wave 2: 分析数据，识别问题（低分skill、异常日志）                  ║
║  Wave 3: 触发修复（优化skill、清理日志、归档session）              ║
║  Wave 4: 生成健康报告                                            ║
╚══════════════════════════════════════════════════════════════════╝
"""
import sys
import json
import logging
import sqlite3
from datetime import datetime
from pathlib import Path

LOG_FILE = Path.home() / ".hermes/logs/swarm_hermes.log"
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(LOG_FILE), logging.StreamHandler()]
)
logger = logging.getLogger(__name__)

HERMES_DIR = Path.home() / ".hermes"
DASHBOARD_DB = Path.home() / ".skillclaw/dashboard.db"


# ── DAG 定义 ─────────────────────────────────────────────────────────
# 每个 wave 的任务配置

WAVE1_TASKS = [
    {
        "id": "t1-db-health",
        "description": "检查 Hermes DB 健康状态",
        "files": [],
        "prompt": """
检查 Hermes 数据库健康状态：
1. ~/.hermes/state.db 大小和 WAL checkpoint 状态
2. ~/.skillclaw/dashboard.db 的 session 表行数
3. 是否有超过100MB的 WAL 文件需要 checkpoint

输出 JSON：{"db": str, "wal_mb": float, "sessions": int, "ok": bool}
""",
    },
    {
        "id": "t1-skill-inventory",
        "description": "统计 skill 状态",
        "files": [],
        "prompt": """
统计 ~/.hermes/skills/ 目录：
1. skill 目录总数
2. 哪些 skill 缺少 SKILL.md
3. 哪些 skill 有超过30天的更新记录（按目录 mtime）

输出 JSON：{"total": int, "missing_md": [str], "stale": [str]}
""",
    },
    {
        "id": "t1-evolution-status",
        "description": "检查进化系统状态",
        "files": [],
        "prompt": """
检查 MSTAR 进化系统：
1. hermes_mstar/fitness_tracker.db 的 program 数量
2. hermes_mstar/evolution/evolution_cycles.jsonl 最近3条
3. ~/.hermes/homunculus/observations.jsonl 行数
4. Self-Improving corrections.md 条数

输出 JSON：{"programs": int, "cycles": int, "observations": int, "corrections": int}
""",
    },
]

WAVE2_TASKS = [
    {
        "id": "t2-low-score-skills",
        "description": "识别需要优化的 skill",
        "files": [],
        "prompt": """
从 ~/.skillclaw/dashboard.db 读取所有 skill 的 effectiveness，
找出最低的5个 skill（排除 newly_added），返回：
JSON: {"low_skills": [{"name": str, "eff": float}], "threshold_broken": int}
""",
        "depends_on": ["t1-skill-inventory", "t1-db-health"],
    },
    {
        "id": "t2-error-patterns",
        "description": "分析近期错误模式",
        "files": [],
        "prompt": """
扫描 ~/.hermes/logs/ 下的日志文件，查找最近24小时的错误：
1. "ERROR" 关键字出现次数
2. 最常见的错误类型
3. 是否有进程崩溃（crashed）

输出 JSON：{"error_count": int, "top_errors": [str], "crashes": int}
""",
        "depends_on": ["t1-db-health"],
    },
]

WAVE3_TASKS = [
    {
        "id": "t3-optimize-skills",
        "description": "触发低分 skill 优化",
        "files": [],
        "depends_on": ["t2-low-score-skills"],
        "prompt": """
读取 t2-low-score-skills 的输出，
对每个 eff < 0.35 的 skill，追加一条记录到：
~/.hermes/skills/darwin-skill/results.tsv

格式：{timestamp}\\tAUTO\\t{skill}\\t-\\t-\\tqueued\\tswarm_orchestrator\\tauto-flag\\tdry_run

输出 JSON：{"queued": [str], "count": int}
""",
    },
    {
        "id": "t3-cleanup",
        "description": "清理任务",
        "files": [],
        "depends_on": ["t1-db-health", "t2-error-patterns"],
        "prompt": """
执行清理任务：
1. 如果 WAL > 50MB，输出 "WAL checkpoint needed"
2. 如果 sessions/ 超过500个文件，输出需要清理的文件列表
3. 如果 logs/ 下有超过30天的日志，列出文件名

输出 JSON：{"wal_cleanup": bool, "sessions_to_clean": [str], "old_logs": [str]}
""",
    },
]

WAVE4_TASKS = [
    {
        "id": "t4-report",
        "description": "生成健康报告",
        "files": [],
        "depends_on": ["t1-db-health", "t1-skill-inventory", "t1-evolution-status",
                       "t2-low-score-skills", "t2-error-patterns",
                       "t3-optimize-skills", "t3-cleanup"],
        "prompt": """
汇总所有 wave 的结果，生成 Hermes 系统健康报告：

## Hermes 系统健康报告 — {date}

### 整体健康度
- DB状态: {db_ok}
- Session数: {sessions}
- Skills: {total_skills} (missing_md: {missing_md})
- MSTAR: {programs} programs, {cycles} cycles
- Homunculus: {observations} observations

### 需要关注
- 低分skills: {low_skills}
- 错误次数: {error_count}
- 待清理: {cleanup_needed}

### 已触发操作
- 优化queued: {optimized}
""",
    },
]


def load_json_log(log_path: Path) -> dict:
    """加载 wave 的 JSON 输出"""
    if log_path.exists():
        try:
            return json.loads(log_path.read_text())
        except Exception:
            return {}
    return {}


def run_swarm():
    """运行 swarm orchestrator"""
    OUT_DIR = HERMES_DIR / "logs" / "swarm_wave_outputs"
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # 简单的顺序执行（swarm-orchestrator DAG 调度器保留给复杂任务）
    # 这里用顺序执行 + 依赖检查替代
    results = {}

    logger.info("=" * 70)
    logger.info("Swarm Orchestrator — Hermes Self-Maintenance DAG")
    logger.info("=" * 70)

    all_tasks = WAVE1_TASKS + WAVE2_TASKS + WAVE3_TASKS + WAVE4_TASKS
    task_map = {t["id"]: t for t in all_tasks}

    def deps_ready(task) -> bool:
        deps = task.get("depends_on", [])
        return all(dep in results for dep in deps)

    remaining = list(all_tasks)
    executed = []

    while remaining:
        made_progress = False
        for task in list(remaining):
            if deps_ready(task):
                out_path = OUT_DIR / f"{task['id']}.json"
                prompt = task["prompt"]

                # 替换占位符
                prompt = prompt.format(
                    date=datetime.now().strftime("%Y-%m-%d"),
                    db_ok=results.get("t1-db-health", {}).get("ok", "N/A"),
                    sessions=results.get("t1-db-health", {}).get("sessions", 0),
                    total_skills=results.get("t1-skill-inventory", {}).get("total", 0),
                    missing_md=len(results.get("t1-skill-inventory", {}).get("missing_md", [])),
                    programs=results.get("t1-evolution-status", {}).get("programs", 0),
                    cycles=results.get("t1-evolution-status", {}).get("cycles", 0),
                    observations=results.get("t1-evolution-status", {}).get("observations", 0),
                    low_skills=json.dumps(results.get("t2-low-score-skills", {}).get("low_skills", [])),
                    error_count=results.get("t2-error-patterns", {}).get("error_count", 0),
                    cleanup_needed=results.get("t3-cleanup", {}),
                    optimized=len(results.get("t3-optimize-skills", {}).get("queued", [])),
                )

                logger.info(f"Executing: {task['id']}")
                result = _execute_task(task["id"], prompt)
                results[task["id"]] = result
                out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False))
                executed.append(task)
                remaining.remove(task)
                made_progress = True

        if not made_progress:
            logger.error(f"Circular dependency or missing deps! Remaining: {[t['id'] for t in remaining]}")
            break

    logger.info(f"\nSwarm complete! Executed {len(executed)} tasks:")
    for t in executed:
        logger.info(f"  [{t['id']}] → {results.get(t['id'], {}).get('summary', 'OK')}")

    return {"success": True, "tasks_executed": len(executed), "results": results}


def _execute_task(task_id: str, prompt: str) -> dict:
    """执行单个任务（使用 hermes-agent subprocess）"""
    # 使用 hermes-agent 执行
    agent_bin = HERMES_DIR / "hermes-agent" / "venv" / "bin" / "hermes-agent"
    if not agent_bin.exists():
        return {"error": f"hermes-agent not found at {agent_bin}", "task_id": task_id}

    try:
        import subprocess
        result = subprocess.run(
            [str(agent_bin), "--acp", "--stdio"],
            input=prompt.encode("utf-8"),
            capture_output=True,
            timeout=60,
        )
        output = result.stdout.decode("utf-8", errors="replace")
        # 尝试提取 JSON
        try:
            # 找第一个 { ... }
            start = output.find("{")
            end = output.rfind("}") + 1
            if start >= 0 and end > start:
                parsed = json.loads(output[start:end])
                parsed["summary"] = f"{task_id} completed"
                return parsed
        except Exception:
            pass
        return {"raw_output": output[:500], "summary": f"{task_id} completed", "task_id": task_id}
    except subprocess.TimeoutExpired:
        return {"error": "timeout", "summary": f"{task_id} timeout", "task_id": task_id}
    except Exception as e:
        return {"error": str(e), "summary": f"{task_id} error", "task_id": task_id}


if __name__ == "__main__":
    result = run_swarm()
    logger.info(f"Final result: {result.get('tasks_executed', 0)} tasks executed")
    sys.exit(0 if result.get("success") else 1)
