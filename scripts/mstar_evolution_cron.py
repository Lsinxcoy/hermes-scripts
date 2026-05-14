#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════╗
║  Hermes MSTAR Phase 2 — hermes_mstar Evolution Engine Cron       ║
║  使用新的 hermes_mstar 包（而非旧mstar/）运行进化周期              ║
║  Schedule: 每天 09:00 via crontab                               ║
╚══════════════════════════════════════════════════════════════════╝
"""
import sys
import json
import logging
from datetime import datetime
from pathlib import Path

# hermes_mstar 在 ~/.hermes/hermes_mstar/，venv python 找不到它
_HERMES_DIR = Path.home() / ".hermes"
if str(_HERMES_DIR) not in sys.path:
    sys.path.insert(0, str(_HERMES_DIR))

LOG_FILE = Path.home() / ".hermes/logs/mstar_evolution.log"
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_FILE),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


def run_evolution():
    """运行 hermes_mstar 进化周期"""
    from hermes_mstar.memory_program import EpisodeResult
    from hermes_mstar.evolution.fitness_tracker import FitnessTracker
    from hermes_mstar.evolution.evolution_engine import EvolutionEngine
    from hermes_mstar.evolution.forgetting import ForgettingMechanism

    HERMES_DIR = Path.home() / ".hermes"
    DB_PATH = HERMES_DIR / "hermes_mstar" / "fitness_tracker.db"

    start_time = datetime.now()
    logger.info("=" * 70)
    logger.info("MSTAR Phase 2 Evolution Cycle — hermes_mstar v2.0")
    logger.info("=" * 70)

    try:
        # ── 1. 初始化核心组件 ───────────────────────────────────────────────
        tracker = FitnessTracker(db_path=str(DB_PATH))
        logger.info(f"FitnessTracker: {len(tracker.get_all_skills())} programs loaded")

        engine = EvolutionEngine(
            fitness_tracker=tracker,
        )

        # ── 2. 收集上次运行以来的 session 评估 ─────────────────────────────
        sessions_dir = HERMES_DIR / "sessions"
        session_files = sorted(sessions_dir.glob("*.json"), key=lambda p: p.stat().st_mtime)
        # 取最近 20 个 session
        recent = session_files[-20:] if len(session_files) > 20 else session_files

        logger.info(f"Evaluating {len(recent)} recent sessions")
        eval_count = 0
        for sf in recent:
            try:
                data = json.loads(sf.read_text(encoding="utf-8"))
                messages = data.get("messages", [])
                if not messages:
                    continue

                # 解析 session 结果
                last_msg = messages[-1] if messages else {}
                content = last_msg.get("content", [])
                if isinstance(content, list):
                    text = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
                else:
                    text = str(content)

                # 判断成功：回复中包含 "完成" 或非错误结尾
                is_success = not any(k in text.lower() for k in [
                    "error", "failed", "crashed", "traceback"
                ])

                quality = 0.85 if is_success else 0.3
                ep = EpisodeResult(success=is_success, quality=quality, confidence=0.7)
                engine.evaluate_session(sf.name, ep)
                eval_count += 1
            except Exception as e:
                logger.debug(f"Skipping {sf.name}: {e}")

        logger.info(f"Evaluated {eval_count} sessions")

        # ── 3. 触发进化 ─────────────────────────────────────────────────────
        result = engine.trigger_manual_evolution()
        logger.info(f"Evolution result: {result}")

        stats = engine.get_statistics()
        logger.info(f"Stats: {json.dumps(stats, indent=2, default=str)}")

        duration = (datetime.now() - start_time).total_seconds()
        logger.info(f"Duration: {duration:.2f}s")
        logger.info("Evolution cycle completed ✅")

        return {"success": True, "sessions_eval": eval_count, "duration": duration, "stats": stats}

    except Exception as e:
        logger.error(f"Evolution failed: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return {"success": False, "error": str(e)}


if __name__ == "__main__":
    result = run_evolution()
    sys.exit(0 if result.get("success") else 1)
