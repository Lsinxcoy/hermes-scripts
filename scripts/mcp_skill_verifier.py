#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════╗
║  MCP Skill Verifier — 后台守护进程                              ║
║  每30分钟检查 skill 可用性，发现问题立即记录                      ║
║  集成到 Hermes 自维护循环                                       ║
╚══════════════════════════════════════════════════════════════════╝
"""
import sys
import json
import time
import logging
import sqlite3
import subprocess
from datetime import datetime
from pathlib import Path

LOG_FILE = Path.home() / ".hermes/logs/skill_verifier.log"
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(LOG_FILE), logging.StreamHandler()]
)
logger = logging.getLogger(__name__)

HERMES_DIR = Path.home() / ".hermes"
SKILLS_DIR = HERMES_DIR / "skills"
VERIFIER_DB = HERMES_DIR / ".skillclaw" / "skill_verifier.db"


# ── Skill 可用性检查 ──────────────────────────────────────────────
def check_skill_availability(skill_name: str, skill_dir: Path) -> dict:
    """检查单个 skill 的可用性"""
    skill_md = skill_dir / "SKILL.md"
    result = {
        "skill": skill_name,
        "has_skill_md": skill_md.exists(),
        "md_size": skill_md.stat().st_size if skill_md.exists() else 0,
        "md_age_days": 0,
        "has_scripts": False,
        "broken_scripts": [],
        "issues": [],
    }

    if not result["has_skill_md"]:
        result["issues"].append("MISSING_SKILL_MD")
        return result

    # 检查 md 年龄
    md_age = (datetime.now() - datetime.fromtimestamp(skill_md.stat().st_mtime)).days
    result["md_age_days"] = md_age
    if md_age > 90:
        result["issues"].append(f"STALE_MD({md_age}d)")

    # 检查 scripts/
    scripts_dir = skill_dir / "scripts"
    if scripts_dir.exists():
        result["has_scripts"] = True
        for script in scripts_dir.iterdir():
            if script.suffix in (".py", ".sh", ".js"):
                # 检查可执行性
                if script.suffix == ".py":
                    try:
                        result_check = subprocess.run(
                            ["python3", "-m", "py_compile", str(script)],
                            capture_output=True, timeout=5
                        )
                        if result_check.returncode != 0:
                            result["broken_scripts"].append(f"{script.name}: syntax error")
                    except Exception as e:
                        result["broken_scripts"].append(f"{script.name}: {e}")

    return result


def scan_all_skills() -> list:
    """扫描所有 skills（递归查找 SKILL.md）"""
    skills = []
    if not SKILLS_DIR.exists():
        return skills

    # Skills 嵌套在 category 子目录下，如：
    # ~/.hermes/skills/creative/creative/baoyu-comic/SKILL.md
    for category_dir in SKILLS_DIR.iterdir():
        if not category_dir.is_dir() or category_dir.name.startswith("."):
            continue
        for subdir in category_dir.iterdir():
            if not subdir.is_dir() or subdir.name.startswith("."):
                continue
            # 二级嵌套
            if (subdir / "SKILL.md").exists():
                skills.append((subdir.name, subdir))
            else:
                # 三级嵌套 (category/category/skill/)
                for skill_dir in subdir.iterdir():
                    if skill_dir.is_dir() and not skill_dir.name.startswith("."):
                        if (skill_dir / "SKILL.md").exists():
                            skills.append((skill_dir.name, skill_dir))
    return skills


def init_verifier_db():
    """初始化验证数据库"""
    VERIFIER_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(VERIFIER_DB))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS skill_verifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            skill TEXT NOT NULL,
            timestamp TEXT NOT NULL,
            has_skill_md INTEGER,
            md_size INTEGER,
            md_age_days INTEGER,
            has_scripts INTEGER,
            broken_scripts TEXT,
            issues TEXT,
            verified INTEGER DEFAULT 1
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS skill_issues (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            skill TEXT NOT NULL,
            issue_type TEXT NOT NULL,
            detail TEXT,
            timestamp TEXT NOT NULL,
            resolved INTEGER DEFAULT 0
        )
    """)
    conn.commit()
    conn.close()


def record_verification(result: dict):
    """记录验证结果到数据库"""
    conn = sqlite3.connect(str(VERIFIER_DB))
    conn.execute("""
        INSERT INTO skill_verifications
        (skill, timestamp, has_skill_md, md_size, md_age_days, has_scripts, broken_scripts, issues)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        result["skill"],
        datetime.now().isoformat(),
        int(result["has_skill_md"]),
        result["md_size"],
        result["md_age_days"],
        int(result["has_scripts"]),
        json.dumps(result["broken_scripts"]),
        json.dumps(result["issues"]),
    ))

    # 记录新问题
    for issue in result["issues"]:
        existing = conn.execute(
            "SELECT id FROM skill_issues WHERE skill=? AND issue_type=? AND resolved=0",
            (result["skill"], issue)
        ).fetchone()
        if not existing:
            conn.execute("INSERT INTO skill_issues (skill, issue_type, detail, timestamp) VALUES (?, ?, ?, ?)",
                        (result["skill"], issue, json.dumps(result), datetime.now().isoformat()))

    conn.commit()
    conn.close()


def get_unresolved_issues() -> list:
    """获取未解决的问题"""
    conn = sqlite3.connect(str(VERIFIER_DB))
    rows = conn.execute(
        "SELECT skill, issue_type, detail, timestamp FROM skill_issues WHERE resolved=0 ORDER BY timestamp DESC"
    ).fetchall()
    conn.close()
    return [{"skill": r[0], "issue": r[1], "detail": r[2], "timestamp": r[3]} for r in rows]


def run_verification():
    """运行一次完整验证"""
    logger.info("=" * 60)
    logger.info("MCP Skill Verifier — Starting verification")
    logger.info("=" * 60)

    init_verifier_db()
    skills = scan_all_skills()
    logger.info(f"Scanning {len(skills)} skills")

    all_results = []
    issues_found = 0
    for name, path in skills:
        result = check_skill_availability(name, path)
        record_verification(result)
        all_results.append(result)
        if result["issues"]:
            logger.warning(f"  [!] {name}: {result['issues']}")
            issues_found += 1
        else:
            logger.info(f"  [OK] {name}")

    logger.info(f"Verification complete: {len(skills)} scanned, {issues_found} with issues")

    unresolved = get_unresolved_issues()
    if unresolved:
        logger.info(f"Unresolved issues: {len(unresolved)}")
        for u in unresolved[:5]:
            logger.info(f"  {u['skill']}: {u['issue']}")

    return {
        "scanned": len(skills),
        "issues_found": issues_found,
        "unresolved": len(unresolved),
    }


if __name__ == "__main__":
    result = run_verification()
    logger.info(f"Result: {result}")
    sys.exit(0)
