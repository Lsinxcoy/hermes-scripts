#!/usr/bin/env python3
"""
HERMES Self-Improving Engine v4.1 — 自我进化引擎

v4.0 → v4.1 修复:
  - Bugfix: 状态机跳步 — Emerging 门槛从 count==1 改为 count<=2
  - Bugfix: 周均分加 ISO 周过滤，不再用最后14条代替本周数据
  - Bugfix: 心跳内每 tick 只运行一次 bandit upgrade check
  - Bugfix: reflect --deep 不再调用 cmd_heartbeat
  - Bugfix: patterns 双轨合并 — 活跃模式同步到 memory.md
  - Bugfix: upgrade-log 列对齐 — From 栏位用 previous_status 而非 type

v4.1 → v4.2 修复 + 移植:
  - Bugfix: apply --dry-run 时 bandit 预览值与实际不一致（bandit检查被跳过）
  - Bugfix: root-cause 报告的 avg_eff 使用全量数据而非 ISO 周过滤
  -移植: _validate_and_repair 每次 _save_corrections 时自动调用（数据自愈）
  -移植: cmd_memory 统一查询所有存储文件
  -移植: index.md 知识库索引（每次 heartbeat 自动更新）
  -移植: principle-alignment.md 心智对齐状态追踪（心跳时检查）
  -移植: Domain/Project 目录结构和 scope 激活隔离

Usage:
  python self_improving.py score "任务名" --accuracy 8 ...
  python self_improving.py correct "错误" "正确做法" <source>
  python self_improving.py reinforce "成功决策" --context <type> --tags <tags>
  python self_improving.py apply <correction_id> [--pre-score N] [--post-score N]
  python self_improving.py deprecate <correction_id> <reason>
  python self_improving.py search "<关键词>"
  python self_improving.py forget "<内容>"
  python self_improving.py status
  python self_improving.py heartbeat
  python self_improving.py report [--weekly]
  python self_improving.py tune-thresholds [--apply]
  python self_improving.py recommend "<topic>"
  python self_improving.py root-cause
  python self_improving.py reflect [--deep]
  python self_improving.py reactivate [--list|--accept <id>|--dismiss <id>]
  python self_improving.py sanity   # 新增: 完整性自检
"""

import argparse
import math
import random
import re
import shutil
import sys
import uuid as _uuid_module
from datetime import datetime, timedelta
from math import lgamma
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

# ─── Bayesian Effectiveness ───────────────────────────────────────────────────

def beta_eff_conf(n_success: int, n_total: int, confidence: float = 0.95) -> Tuple[float, float, float]:
    """Bayesian effectiveness with Wilson score credible interval.

    Uses Beta(1,1) uniform prior → posterior Beta(1+n_success, 1+n_total-n_success).
    Returns (mean, lower, upper) credible interval.
    effectiveness is capped at [0,1].
    """
    n_success = min(n_success, n_total)
    if n_total == 0:
        return 0.0, 0.0, 1.0
    alpha_post = 1 + n_success
    beta_post  = 1 + n_total - n_success
    mean = alpha_post / (alpha_post + beta_post)
    z = 1.96  # 95% confidence
    p = n_success / n_total
    denom = 1 + z**2 / n_total
    center = (p + z**2 / (2 * n_total)) / denom
    margin = z * math.sqrt((p * (1 - p) + z**2 / (4 * n_total)) / n_total) / denom
    return mean, max(0.0, center - margin), min(1.0, center + margin)


# ─── Paths ───────────────────────────────────────────────────────────────────

HERMES      = Path.home() / ".hermes"
SI          = HERMES / "self-improving"
SCRIPTS_DIR = HERMES / "scripts"
ARCHIVE_DIR = SI / "archive"
BACKUP_DIR  = SI / "backups"

for d in [SI, SI / "evolution-log", SI / "quality", SI / "domains", SI / "projects",
          ARCHIVE_DIR, BACKUP_DIR, SCRIPTS_DIR]:
    d.mkdir(parents=True, exist_ok=True)

CORR_FILE        = SI / "corrections.md"
MEMORY_FILE      = SI / "memory.md"    # v4.2: restored for cmd_memory
REINF_FILE       = SI / "reinforcements.md"
UPGRADE_LOG_FILE = SI / "upgrade-log.md"
REACT_FILE       = SI / "reactivations.md"
PALIGN_FILE      = SI / "principle-alignment.md"
QUALITY_FILE     = SI / "quality" / "scores.md"
PATTERNS_FILE    = SI / "quality" / "patterns.md"
INDEX_FILE       = SI / "index.md"
HEARTBEAT_FILE   = SI / "heartbeat-state.md"
TRIGGERS_FILE    = SI / "evolution-log" / "triggers.md"
WEEKLY_FILE      = SI / "evolution-log" / "weekly.md"
REFLECT_FILE     = SI / "reflection-log.md"
THRESHOLDS_FILE  = SI / "thresholds.md"
BANDIT_FILE      = SI / "bandit-state.md"

# ─── Quality Dimensions ───────────────────────────────────────────────────────

DIMS    = ["Accuracy", "Completeness", "Efficiency", "Satisfaction", "Reusability"]
WEIGHTS = {"Accuracy": 0.30, "Completeness": 0.25, "Efficiency": 0.20,
           "Satisfaction": 0.15, "Reusability": 0.10}
DIM_KEYS = {d.lower(): d for d in DIMS}

# ─── Correction Types & Scopes ───────────────────────────────────────────────

ROOT_CAUSE_CATEGORIES = [
    "knowledge_gap", "inattention", "complexity",
    "external", "assumption", "process",
]

CORRECTION_TYPES  = ["Format", "Technical", "Communication", "Project", "Temporary", "Other"]
CORRECTION_SCOPES = ["Global", "Domain", "Project", "Temp"]
CORRECTION_STATUSES = ["Tentative", "Emerging", "Pending", "Confirmed", "Deprecated", "Resolved"]

# ─── Upgrade Rules (data-driven) ─────────────────────────────────────────────

UPGRADE_RULES: Dict[str, Dict[str, Any]] = {
    "Emerging_to_Confirmed": {
        "min_trigger_count": 5,
        "min_effectiveness": 0.85,
        "description": "trigger_count >= 5 AND effectiveness >= 0.85",
    },
    "Confirmed_to_Deprecated": {
        "days_inactive": 60,
        "min_effectiveness": 0.40,
        "description": "60 days inactive OR effectiveness < 0.40",
    },
}

# ─── Reinforce confidence tiers (with time-decay) ──────────────────────────

REINFORCE_TIERS = [
    (1,  1,  0.60),
    (2,  3,  0.75),
    (4,  5,  0.85),
    (6,  9,  0.92),
    (10, None, 0.97),
]

def _reinforce_confidence(n: int, days_since: int = 0) -> float:
    """Confidence with linear time decay: -0.05 per year, floor at 0.3."""
    base = 0.60
    for lo, hi, conf in REINFORCE_TIERS:
        if hi is None:
            if n >= lo:
                base = conf
                break
        elif lo <= n <= hi:
            base = conf
            break
    # Decay: -0.05 per 365 days, floor 0.30
    decay = (days_since / 365) * 0.05
    return max(0.30, base - decay)

# ─── Helpers ─────────────────────────────────────────────────────────────────

def ts():     return datetime.now().strftime("%Y-%m-%d %H:%M")
def date_str(): return datetime.now().strftime("%Y-%m-%d")
def now():    return datetime.now()

def init_file(path: Path, header: str = ""):
    if not path.exists():
        path.write_text(header + "\n")

def calc_score(accuracy=5, completeness=5, efficiency=5, satisfaction=5, reusability=5) -> float:
    return sum((
        accuracy     * WEIGHTS["Accuracy"],
        completeness * WEIGHTS["Completeness"],
        efficiency   * WEIGHTS["Efficiency"],
        satisfaction * WEIGHTS["Satisfaction"],
        reusability  * WEIGHTS["Reusability"],
    ))

def next_corr_id() -> str:
    """Generate short-UUID correction ID."""
    return str(_uuid_module.uuid4())[:8]

def next_reinf_id() -> str:
    """Generate reinforcement ID."""
    if not REINF_FILE.exists():
        return "rf_001"
    content = REINF_FILE.read_text()
    ids = re.findall(r"rf_(\d+)", content)
    n = max((int(i) for i in ids), default=0) + 1
    return f"rf_{n:03d}"

def next_react_id() -> str:
    if not REACT_FILE.exists():
        return "react_001"
    content = REACT_FILE.read_text()
    ids = re.findall(r"react_(\d+)", content)
    n = max((int(i) for i in ids), default=0) + 1
    return f"react_{n:03d}"

def backup_file(path: Path):
    """Create timestamped backup, keep only 10 most recent."""
    if path.exists():
        ts_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        bak = BACKUP_DIR / f"{path.name}.{ts_str}.bak"
        shutil.copy2(path, bak)
        # Prune old backups — keep 10 most recent (oldest by mtime get deleted)
        # Bugfix v4.2: backups sorted ASC by mtime → oldest first; [10:] = keep newest 10
        backups = sorted(BACKUP_DIR.glob(f"{path.name}.*.bak"), key=lambda p: p.stat().st_mtime)
        for old in backups[10:]:
            old.unlink()

# ─── YAML helpers ─────────────────────────────────────────────────────────────

def load_yaml(path: Path) -> List[Dict]:
    if not path.exists():
        return []
    try:
        content = path.read_text()
        if not content.strip():
            return []
        return yaml.safe_load(content) or []
    except Exception:
        return []

def save_yaml(path: Path, data: List[Dict]):
    content = yaml.dump(data, allow_unicode=True, sort_keys=False)
    path.write_text(content)

# ─── Init Files ───────────────────────────────────────────────────────────────

def ensure_headers():
    init_file(CORR_FILE,
        "| Date | UUID | Type | Scope | What I Got Wrong | Correct Answer | Source | Status | "
        "TriggerCount | SuccessCount | Effectiveness | PreScore | PostScore | QualityDelta | "
        "RootCauseCategory | RootCause | LastTriggered | DeprecatedReason |\n"
        "|------|------|------|-------|-----------------|----------------|--------|--------|"
        "-------------|-------------|---------------|----------|-----------|-------------|"
        "------------------|-----------|---------------|-----------------|\n"
    )
    init_file(REINF_FILE,
        "# 正向强化信号\n\n"
        "| Date | ID | Signal | Context | SuccessCount | LastSuccess | Confidence | Tags |\n"
        "|------|----|--------|---------|-------------|------------|------------|------|\n"
    )
    init_file(UPGRADE_LOG_FILE,
        "| Date | CorrectionID | From | To | Trigger | Evidence |\n"
        "|------|-------------|------|-----|---------|---------|\n"
    )
    init_file(REACT_FILE,
        "| Date | ID | ArchiveID | TriggerIssue | Similarity | OriginalCause | "
        "OriginalSolution | Status | ReviewNote |\n"
        "|------|----|-----------|-------------|------------|--------------|"
        "-----------------|--------|------------|\n"
    )
    init_file(PALIGN_FILE,
        "| Principle | Score | Trend | Evidence | LastUpdated |\n"
        "|-----------|-------|-------|---------|------------|\n"
    )
    init_file(QUALITY_FILE,
        "| Date | Task | Accuracy | Completeness | Efficiency | Satisfaction | Reusability | Total | Triggered |\n"
        "|------|------|----------|-------------|------------|-------------|-------------|-------|-----------|\n"
    )
    init_file(PATTERNS_FILE,
        "# 质量模式分析\n\n## 待处理模式\n\n## 活跃模式\n\n## 已确认模式\n\n## 归档模式\n\n"
    )
    init_file(TRIGGERS_FILE,
        "| Date | Trigger | Type | Details |\n"
        "|------|---------|------|-----------|\n"
    )
    init_file(WEEKLY_FILE,
        "# 周度进化报告\n\n## 第 N 周\n\n### 任务统计\n"
        "- 总任务数:\n- 平均质量分:\n- 触发进化次数:\n\n"
    )
    init_file(INDEX_FILE,
        "# Memory Index\n\n## HOT Tier\n\n## WARM Tier\n\n## COLD Tier\n\n"
    )
    init_file(HEARTBEAT_FILE,
        "# Heartbeat State\n\n## 上次检查\n"
        "- 时间: never\n- 状态: UNKNOWN\n\n## 待处理项\n\n"
    )
    init_file(REFLECT_FILE,
        "| Date | Lens | Topic | KeyInsight | Action |\n"
        "|------|------|-------|------------|--------|\n"
    )
    init_file(THRESHOLDS_FILE,
        "# 可调阈值\n\n## 当前阈值\n\n"
        "### Emerging → Confirmed\n"
        "- min_trigger_count: 5\n"
        "- min_effectiveness: 0.85\n\n"
        "### Confirmed → Deprecated\n"
        "- days_inactive: 60\n"
        "- min_effectiveness: 0.40\n\n"
        "## 阈值调优历史\n\n"
        "| Date | Event | OldValue | NewValue | Reason |\n"
        "|------|-------|----------|---------|--------|\n"
    )

# ─── Corrections CRUD ─────────────────────────────────────────────────────────

def _parse_corrections() -> List[Dict]:
    if not CORR_FILE.exists():
        return []
    content = CORR_FILE.read_text()
    rows = []
    for line in content.splitlines():
        if not line.startswith("|") or "---" in line or line.startswith("| Date |"):
            continue
        # Handle escaped pipes (\|) to avoid column misalignment
        line_sanitized = line.replace("\\|", "\x00")
        parts = [p.strip().replace("\x00", "|") for p in line_sanitized.split("|")[1:-1]]
        if len(parts) < 11:
            continue
        # Require UUID field to be non-empty hex-like (>=8 hex chars)
        uuid_ok = len(parts) > 1 and len(parts[1]) >= 8 and re.match(r"^[0-9a-f]+$", parts[1], re.I)
        if uuid_ok and len(parts) >= 18:
            try:
                int(parts[1], 16)
                rows.append({
                    "date":               parts[0],
                    "uuid":              parts[1],
                    "type":              parts[2],
                    "scope":             parts[3],
                    "issue":             parts[4],
                    "solution":          parts[5],
                    "source":            parts[6],
                    "status":            parts[7],
                    "trigger_count":     int(parts[8]) if parts[8].isdigit() else 0,
                    "success_count":     int(parts[9]) if parts[9].isdigit() else 0,
                    "effectiveness":     float(parts[10]) if parts[10] and re.match(r"^-?\d+\.?\d*$", parts[10]) else 0.0,
                    "pre_score":         float(parts[11]) if parts[11] and re.match(r"^-?\d+\.?\d*$", parts[11]) else None,
                    "post_score":        float(parts[12]) if parts[12] and re.match(r"^-?\d+\.?\d*$", parts[12]) else None,
                    "quality_delta":     float(parts[13]) if parts[13] and re.match(r"^-?\d+\.?\d*$", parts[13]) else 0.0,
                    "root_cause_category": parts[14] if len(parts) > 14 and parts[14] else None,
                    "root_cause":        parts[15] if len(parts) > 15 and parts[15] else None,
                    "last_triggered":    parts[16] if len(parts) > 16 and parts[16] else None,
                    "deprecated_reason": parts[17] if len(parts) > 17 and parts[17] else None,
                })
                continue
            except ValueError:
                # Bugfix v4.2: must continue, don't fall through to backward compat.
                # New-format row that failed UUID validation is likely corrupted;
                # backward compat is only for genuinely old rows (no UUID at all).
                continue
        # Backward compat: old format without UUID or 12-col
        if len(parts) >= 12:
            try:
                rows.append({
                    "date":               parts[0],
                    "uuid":              None,
                    "type":              parts[1] if len(parts) > 1 else "Other",
                    "scope":             parts[2] if len(parts) > 2 else "Global",
                    "issue":             parts[3] if len(parts) > 3 else "",
                    "solution":          parts[4] if len(parts) > 4 else "",
                    "source":            parts[5] if len(parts) > 5 else "",
                    "status":            parts[6] if len(parts) > 6 and parts[6] in CORRECTION_STATUSES else "Tentative",
                    "trigger_count":     int(parts[7]) if len(parts) > 7 and parts[7].isdigit() else 0,
                    "success_count":     int(parts[8]) if len(parts) > 8 and parts[8].isdigit() else 0,
                    "effectiveness":     float(parts[9]) if len(parts) > 9 and parts[9] and re.match(r"^-?\d+\.?\d*$", parts[9]) else 0.0,
                    "pre_score":         float(parts[10]) if len(parts) > 10 and parts[10] and re.match(r"^-?\d+\.?\d*$", parts[10]) else None,
                    "post_score":        float(parts[11]) if len(parts) > 11 and parts[11] and re.match(r"^-?\d+\.?\d*$", parts[11]) else None,
                    "quality_delta":     0.0,
                    "root_cause_category": None,
                    "root_cause":        None,
                    "last_triggered":    None,
                    "deprecated_reason": None,
                })
            except ValueError:
                # Skip rows with unparseable numeric fields (corrupted rows)
                continue
    return rows

def _escape_pipe(text: str) -> str:
    """Escape pipe chars inside field values to prevent CSV column misalignment."""
    if not text:
        return ""
    return text.replace("|", "\\|").replace("\n", " ")


def _save_corrections(corrections: List[Dict]):
    corrections = _validate_and_repair(corrections)
    header = (
        "| Date | UUID | Type | Scope | What I Got Wrong | Correct Answer | Source | Status | "
        "TriggerCount | SuccessCount | Effectiveness | PreScore | PostScore | QualityDelta | "
        "RootCauseCategory | RootCause | LastTriggered | DeprecatedReason |\n"
        "|------|------|------|-------|-----------------|----------------|--------|--------|"
        "-------------|-------------|---------------|----------|-----------|-------------|"
        "------------------|-----------|---------------|-----------------|\n"
    )
    rows = []
    for c in corrections:
        rows.append(
            f"| {c['date']} | {c.get('uuid') or ''} | {c['type']} | {c['scope']} | "
            f"{_escape_pipe(c['issue'])} | {_escape_pipe(c['solution'])} | {c['source']} | {c['status']} | "
            f"{c['trigger_count']} | {c['success_count']} | {c['effectiveness']:.2f} | "
            f"{c['pre_score'] if c['pre_score'] is not None else ''} | "
            f"{c['post_score'] if c['post_score'] is not None else ''} | "
            f"{c.get('quality_delta', 0.0):.2f} | "
            f"{c.get('root_cause_category') or ''} | {_escape_pipe(c.get('root_cause'))} | "
            f"{c.get('last_triggered') or ''} | {c.get('deprecated_reason') or ''} |"
        )
    CORR_FILE.write_text(header + "\n".join(rows) + "\n")
    return corrections

def _validate_and_repair(corrections: List[Dict]) -> List[Dict]:
    fixed = 0
    for c in corrections:
        for key in ["trigger_count", "success_count"]:
            if key not in c:
                c[key] = 0
        for key in ["effectiveness", "quality_delta"]:
            if key not in c:
                c[key] = 0.0
        for key in ["pre_score", "post_score", "root_cause_category", "root_cause",
                    "last_triggered", "deprecated_reason", "uuid"]:
            if key not in c:
                c[key] = None if key in ("pre_score", "post_score") else ""

        # Repair effectiveness cap
        if c["trigger_count"] > 0:
            calc_eff = min(c["success_count"] / c["trigger_count"], 1.0)
            if abs(calc_eff - c["effectiveness"]) > 0.01:
                c["effectiveness"] = calc_eff
                fixed += 1
        else:
            c["effectiveness"] = 0.0

        if c["status"] not in CORRECTION_STATUSES:
            c["status"] = "Tentative"
            fixed += 1

    if fixed > 0:
        print(f"  [V] 已自动修复 {fixed} 条记录")
    return corrections

def _find_correction(corr_id: str) -> Optional[Tuple[int, Dict]]:
    """Find correction by UUID (exact), numeric index, or fuzzy match."""
    corrections = _parse_corrections()
    for i, c in enumerate(corrections):
        if c.get("uuid") == corr_id:
            return i, c
    try:
        idx = int(corr_id)
        if 0 <= idx - 1 < len(corrections):
            return idx - 1, corrections[idx - 1]
    except ValueError:
        pass
    for i, c in enumerate(corrections):
        if corr_id.lower() in c["issue"].lower() or corr_id.lower() in c["type"].lower():
            print(f"[!] Warning: fuzzy match '{corr_id}' — use explicit UUID {c.get('uuid', 'N/A')}")
            return i, c
    return None

# ─── Reinforcements CRUD ──────────────────────────────────────────────────────

def _parse_reinforcements() -> List[Dict]:
    """Parse reinforcements from markdown table format."""
    if not REINF_FILE.exists():
        return []
    rows = []
    for line in REINF_FILE.read_text().splitlines():
        if not line.startswith("|") or "---" in line or line.startswith("| Date |"):
            continue
        parts = [p.strip() for p in line.split("|")[1:-1]]
        if len(parts) < 5:
            continue
        # Parse YAML-like tags
        tags = []
        if len(parts) > 7 and parts[7]:
            tags = [t.strip() for t in parts[7].split(",") if t.strip()]
        rows.append({
            "date":          parts[0] if parts[0] else "",
            "id":           parts[1] if len(parts) > 1 else "",
            "signal":       parts[2] if len(parts) > 2 else "",
            "context":      parts[3] if len(parts) > 3 else "",
            "success_count": int(parts[4]) if len(parts) > 4 and parts[4].isdigit() else 0,
            "last_success": parts[5] if len(parts) > 5 else "",
            "confidence":   float(parts[6]) if len(parts) > 6 and parts[6] else 0.60,
            "tags":         tags,
        })
    return rows

def _save_reinforcements(reinfs: List[Dict]):
    lines = [
        "# 正向强化信号\n",
        "| Date | ID | Signal | Context | SuccessCount | LastSuccess | Confidence | Tags |\n",
        "|------|----|--------|---------|-------------|------------|------------|------|\n",
    ]
    for r in reinfs:
        tags_str = ", ".join(r.get("tags", []))
        lines.append(
            f"| {r.get('date', '')} | {r.get('id', '')} | {r.get('signal', '')} | "
            f"{r.get('context', '')} | {r.get('success_count', 0)} | "
            f"{r.get('last_success', '')} | {r.get('confidence', 0.60):.2f} | {tags_str} |\n"
        )
    REINF_FILE.write_text("".join(lines))

# ─── Commands ─────────────────────────────────────────────────────────────────

def cmd_score(task: str, accuracy=5, completeness=5, efficiency=5, satisfaction=5, reusability=5):
    ensure_headers()
    total = calc_score(accuracy, completeness, efficiency, satisfaction, reusability)
    triggered = "改进" if total < 7 else "正向强化" if total >= 8 else "观察"

    row = (f"| {ts()} | {task} | {accuracy} | {completeness} | {efficiency} | "
           f"{satisfaction} | {reusability} | {total:.1f} | {triggered} |\n")
    content = QUALITY_FILE.read_text()
    QUALITY_FILE.write_text(content + row)

    if total < 7:
        log_trigger("quality_low", "score", f"任务 {task} 评分 {total:.1f} < 7")
        print(f"[!] 评分 {total:.1f} < 7 → 建议运行: correct '<问题>' '<改进>' user")
    elif total >= 8:
        _record_pattern(f"## 活跃模式 — {task} ({date_str()})\n- 评分: {total:.1f}/10\n- 状态: Active Pattern\n")
        log_trigger("quality_high", "pattern", f"任务 {task} 评分 {total:.1f} ≥ 8，已记录正向模式")

    return total


def cmd_correct(wrong: str, correct: str, source: str,
                c_type: str = "Other", scope: str = "Global",
                root_cause: str = "", root_cause_category: str = ""):
    ensure_headers()
    c_type  = c_type  if c_type  in CORRECTION_TYPES  else "Other"
    c_scope = scope   if scope   in CORRECTION_SCOPES else "Global"
    if root_cause_category and root_cause_category not in ROOT_CAUSE_CATEGORIES:
        root_cause_category = ""

    corrections = _parse_corrections()
    same_type_count = sum(1 for c in corrections if c["type"] == c_type)

    # Bugfix v4.1: Fixed state machine ordering
    # Tentative → Emerging → Pending → Confirmed (each type follows this path)
    if same_type_count == 0:
        status = "Tentative"
    elif same_type_count <= 2:
        status = "Emerging"
    else:
        status = "Pending"

    corr_uuid = next_corr_id()
    new_corr = {
        "date":               ts(),
        "uuid":              corr_uuid,
        "type":              c_type,
        "scope":             c_scope,
        "issue":             wrong,
        "solution":          correct,
        "source":            source,
        "status":           status,
        "trigger_count":    0,
        "success_count":    0,
        "effectiveness":     0.0,
        "pre_score":        None,
        "post_score":       None,
        "quality_delta":     0.0,
        "root_cause_category": root_cause_category,
        "root_cause":       root_cause,
        "last_triggered":   None,
        "deprecated_reason": None,
    }
    corrections.append(new_corr)
    _save_corrections(corrections)

    if same_type_count >= 2:
        print(f"[+] 同类纠正 {c_type} ≥ 3 次 → 建议确认升级为 Confirmed Pattern")
        log_trigger("pattern_upgrade", "rule", f"同类纠正 {c_type} ≥ 3 次，待确认")

    log_trigger("correction", "correct", f"[{c_type}/{c_scope}] {wrong}")
    print(f"[+] 纠正已记录 (ID: {corr_uuid}, 状态: {status})")
    if root_cause_category:
        print(f"    root_cause: [{root_cause_category}] {root_cause}")
    return corr_uuid, status


def cmd_reinforce(signal: str, context: str = "", tags: str = ""):
    ensure_headers()
    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    reinfs = _parse_reinforcements()
    existing = None
    for r in reinfs:
        if r.get("signal", "").lower() == signal.lower():
            existing = r
            break

    if existing:
        existing["success_count"] += 1
        existing["last_success"] = date_str()
        # Time-decay confidence — compute AFTER incrementing success_count
        # Bugfix v4.2: moved increment BEFORE confidence calculation
        days_since = 0
        if existing.get("last_success"):
            try:
                last = datetime.strptime(existing["last_success"], "%Y-%m-%d")
                days_since = (datetime.now() - last).days
            except ValueError:
                pass
        n = existing["success_count"]
        existing["confidence"] = _reinforce_confidence(n, days_since)
        if tag_list:
            existing["tags"] = list(set(existing.get("tags", []) + tag_list))
        _save_reinforcements(reinfs)
        print(f"[R] 强化已有信号: {signal}")
        print(f"    success_count={existing['success_count']}, confidence={existing['confidence']:.2f}")
    else:
        new_id = next_reinf_id()
        new_reinf = {
            "date":          date_str(),
            "id":           new_id,
            "signal":       signal,
            "context":      context,
            "success_count": 1,
            "last_success": date_str(),
            "confidence":   0.60,
            "tags":         tag_list,
        }
        reinfs.append(new_reinf)
        _save_reinforcements(reinfs)
        print(f"[+] 强化记录已创建: {new_id}")
        print(f"    signal: {signal}")
        print(f"    context: {context or '(none)'}")
        print(f"    tags: {tag_list or '(none)'}")
    log_trigger("reinforce", "positive", signal)


def cmd_apply(corr_id: str, pre_score: float = None, post_score: float = None,
              quality_delta: float = None, auto: bool = False, dry_run: bool = False):
    corrections = _parse_corrections()
    found = _find_correction(corr_id)
    if not found:
        print(f"[!] 未找到纠正: {corr_id}")
        print(f"    可用的纠正类型: {', '.join(sorted(set(c['type'] for c in corrections)))}")
        return
    idx, corr = found
    if corr["status"] == "Deprecated":
        print(f"[!] 该纠正已被弃用: {corr['issue']}")
        print(f"    原因: {corr.get('deprecated_reason', 'N/A')}")
        return

    trigger_before = corr["trigger_count"]
    if not dry_run:
        backup_file(CORR_FILE)

    corr["trigger_count"] += 1
    corr["last_triggered"] = ts()

    if pre_score is not None and post_score is not None:
        corr["pre_score"] = pre_score
        corr["post_score"] = post_score
        delta = post_score - pre_score
        old_delta = corr.get("quality_delta", 0.0)
        n = corr["trigger_count"]
        corr["quality_delta"] = (old_delta * (n - 1) + delta) / n
        if delta > 0:
            corr["success_count"] += 1
    elif quality_delta is not None:
        corr["quality_delta"] = quality_delta
        if quality_delta > 0:
            corr["success_count"] += 1

    if corr["trigger_count"] > 0:
        corr["effectiveness"] = min(corr["success_count"] / corr["trigger_count"], 1.0)

    corrections[idx] = corr
    # Bugfix v4.2: do NOT save here — _check_upgrade_bandit already saves

    mean_eff, lower, upper = beta_eff_conf(corr["success_count"], corr["trigger_count"])
    delta_str = f", quality_delta={corr.get('quality_delta', 0):+.2f}"
    ci_str = f" 95%CI=[{lower:.2f},{upper:.2f}]" if corr["trigger_count"] > 0 else ""

    print(f"[A] 应用纠正: [{corr['type']}] {corr['issue']}")
    print(f"    trigger_count={trigger_before} → {corr['trigger_count']}, "
          f"effectiveness={mean_eff:.2f}{delta_str}{ci_str}")
    if dry_run:
        print(f"    [DRY-RUN] 未保存")
        _simulate_bandit_upgrade(corr)
    else:
        _check_upgrade_bandit(corr, idx)
        # Bugfix v4.2: _check_upgrade_bandit already calls _save_corrections internally

    log_trigger("apply", "correction",
                 f"[{corr['type']}] {corr['issue']} (eff={corr['effectiveness']:.2f})")


def _simulate_bandit_upgrade(corr: Dict):
    """v4.2: Dry-run bandit simulation — read-only, no file changes.

    Used by apply --dry-run to give accurate preview of what the bandit
    would decide (upgrade to Confirmed or not) without persisting anything.
    """
    if corr["status"] not in ("Emerging", "Pending"):
        return

    bandit_state = {}
    if BANDIT_FILE.exists():
        for line in BANDIT_FILE.read_text().splitlines():
            if not line.startswith("|") or "---" in line or "Arm" in line:
                continue
            parts = [p.strip() for p in line.split("|")]
            if len(parts) >= 5 and parts[1]:
                try:
                    bandit_state[parts[1]] = {
                        "reward":   float(parts[2]),
                        "trials":   int(parts[3]),
                        "upgrades": int(parts[4]),
                    }
                except (ValueError, IndexError):
                    pass

    candidates = []
    best_ucb = -999
    best_key = None
    total_arm_trials = sum(s["trials"] for s in bandit_state.values()) or 1

    for tc in [3, 5, 7, 10]:
        for eff in [0.70, 0.80, 0.85, 0.90]:
            key = f"tc{tc}_eff{eff:.2f}"
            state = bandit_state.get(key, {"reward": 0.0, "trials": 0, "upgrades": 0})
            trials = state["trials"]
            if trials == 0:
                ucb = 100
            else:
                avg_reward = state["reward"]
                ucb = avg_reward + math.sqrt(2 * math.log(total_arm_trials) / trials)
            candidates.append((tc, eff, ucb, key))
            if ucb > best_ucb:
                best_ucb = ucb
                best_key = key

    best_tc, best_eff, _, _ = max(candidates, key=lambda x: x[2])
    qualifies = (corr["trigger_count"] >= best_tc and
                 corr["effectiveness"] >= best_eff and
                 corr["status"] in ("Emerging", "Pending"))

    if qualifies:
        print(f"    [SIMULATE] bandit upgrade: {corr['status']} → Confirmed "
              f"(tc>={best_tc}, eff>={best_eff})")
    else:
        print(f"    [SIMULATE] bandit: 继续等待 (tc>={best_tc}, eff>={best_eff}, "
              f"当前 tc={corr['trigger_count']}, eff={corr['effectiveness']:.2f})")


def _check_upgrade_bandit(corr: Dict, idx: int):
    """Multi-armed bandit for threshold selection. Only acts on Emerging/Pending."""
    if corr["status"] not in ("Emerging", "Pending"):
        return

    corrections = _parse_corrections()

    # Load bandit state (4-col: Arm | AvgReward | Trials | Upgrades)
    bandit_state = {}
    if BANDIT_FILE.exists():
        for line in BANDIT_FILE.read_text().splitlines():
            if not line.startswith("|") or "---" in line or "Arm" in line:
                continue
            parts = [p.strip() for p in line.split("|")]
            if len(parts) >= 5 and parts[1]:
                try:
                    bandit_state[parts[1]] = {
                        "reward":   float(parts[2]),
                        "trials":   int(parts[3]),
                        "upgrades": int(parts[4]),
                    }
                except (ValueError, IndexError):
                    pass

    candidates = []
    best_ucb = -999
    best_key = None

    total_arm_trials = sum(s["trials"] for s in bandit_state.values()) or 1

    for tc in [3, 5, 7, 10]:
        for eff in [0.70, 0.80, 0.85, 0.90]:
            key = f"tc{tc}_eff{eff:.2f}"
            state = bandit_state.get(key, {"reward": 0.0, "trials": 0, "upgrades": 0})
            trials = state["trials"]

            if trials == 0:
                ucb = 100
            else:
                avg_reward = state["reward"]
                # UCB1 formula: avg + sqrt(2 * ln(total) / trials)
                ucb = avg_reward + math.sqrt(2 * math.log(total_arm_trials) / trials)

            candidates.append((tc, eff, ucb, key))
            if ucb > best_ucb:
                best_ucb = ucb
                best_key = key

    best_tc, best_eff, _, _ = max(candidates, key=lambda x: x[2])
    qualifies = (corr["trigger_count"] >= best_tc and
                 corr["effectiveness"] >= best_eff and
                 corr["status"] in ("Emerging", "Pending"))

    # Update bandit state for chosen arm
    state = bandit_state.get(best_key, {"reward": 0.0, "trials": 0, "upgrades": 0})
    state["trials"] += 1

    if qualifies:
        state["upgrades"] += 1
        reward = corr["effectiveness"]
        previous_status = corr["status"]  # e.g. "Emerging" or "Pending"
        corr["status"] = "Confirmed"
        corrections[idx] = corr
        _save_corrections(corrections)

        log_row = (
            f"| {ts()} | {corr.get('uuid','')} | {previous_status} | Confirmed | "
            f"bandit(tc>={best_tc},eff>={best_eff}) | "
            f"trigger_count={corr['trigger_count']}, effectiveness={corr['effectiveness']:.2f} |\n"
        )
        if UPGRADE_LOG_FILE.exists():
            content = UPGRADE_LOG_FILE.read_text()
        else:
            content = "| Date | CorrectionID | From | To | Trigger | Evidence |\n|------|-------------|------|-----|---------|---------|\n"
        UPGRADE_LOG_FILE.write_text(content + log_row)

        print(f"\n[UPGRADE] [{corr['type']}] {corr['issue'][:50]}")
        print(f"  bandit阈值: trigger_count≥{best_tc}, effectiveness≥{best_eff}")
        print(f"  累计升级: {state['upgrades']}/{state['trials']} 次 ({state['upgrades']/state['trials']:.0%})")
        log_trigger("upgrade", "bandit", f"{corr['type']} → Confirmed (bandit)")
    else:
        reward = -0.05
        corrections[idx] = corr
        _save_corrections(corrections)

    # Update running average reward
    n = state["trials"]
    state["reward"] = (state["reward"] * (n - 1) + reward) / n
    bandit_state[best_key] = state

    # Save bandit state
    header = "| Arm | AvgReward | Trials | Upgrades |\n|------|-----------|--------|--------|\n"
    rows = [f"| {k} | {v['reward']:.3f} | {v['trials']} | {v['upgrades']} |"
            for k, v in sorted(bandit_state.items())]
    BANDIT_FILE.write_text(header + "\n".join(rows) + "\n")


def cmd_deprecate(corr_id: str, reason: str = ""):
    corrections = _parse_corrections()
    found = _find_correction(corr_id)
    if not found:
        print(f"[!] 未找到: {corr_id}")
        return
    idx, corr = found
    if corr["status"] == "Deprecated":
        print("[!] 已经是 Deprecated 状态")
        return

    backup_file(CORR_FILE)
    corr["status"] = "Deprecated"
    corr["deprecated_reason"] = reason or "手动弃用"
    corrections[idx] = corr
    _save_corrections(corrections)

    log_row = (
        f"| {ts()} | {corr.get('uuid','')} | {corr['type']} | Deprecated | "
        f"manual | reason={reason or '手动弃用'} |\n"
    )
    if UPGRADE_LOG_FILE.exists():
        content = UPGRADE_LOG_FILE.read_text()
    else:
        content = "| Date | CorrectionID | From | To | Trigger | Evidence |\n|------|-------------|------|-----|---------|---------|\n"
    UPGRADE_LOG_FILE.write_text(content + log_row)

    print(f"[DEPRECATED] [{corr['type']}] {corr['issue']}")
    print(f"  原因: {reason or '手动弃用'}")
    log_trigger("deprecate", "correction", f"{corr['type']} → Deprecated: {reason}")


def _check_deprecations() -> int:
    rules = UPGRADE_RULES["Confirmed_to_Deprecated"]
    corrections = _parse_corrections()
    deprecated = 0
    now = datetime.now()

    for i, c in enumerate(corrections):
        if c["status"] != "Confirmed":
            continue

        if c["effectiveness"] < rules["min_effectiveness"]:
            c["status"] = "Deprecated"
            c["deprecated_reason"] = f"effectiveness {c['effectiveness']:.2f} < {rules['min_effectiveness']}"
            deprecated += 1
            _log_upgrade_event(c, "effectiveness", rules['min_effectiveness'])
            corrections[i] = c
            continue

        if c.get("last_triggered"):
            try:
                last = datetime.strptime(c["last_triggered"], "%Y-%m-%d %H:%M")
                days_inactive = (now - last).days
                if days_inactive >= rules["days_inactive"]:
                    c["status"] = "Deprecated"
                    c["deprecated_reason"] = f"inactive {days_inactive} days (>{rules['days_inactive']})"
                    deprecated += 1
                    _log_upgrade_event(c, "inactive", rules['days_inactive'])
                    corrections[i] = c
            except ValueError:
                pass

    if deprecated > 0:
        _save_corrections(corrections)
        print(f"  [DEPRECATE] 自动弃用: {deprecated} 条 Confirmed 规则")
    return deprecated


def _log_upgrade_event(corr: Dict, trigger_type: str, threshold: Any):
    log_row = (
        f"| {ts()} | {corr.get('uuid','')} | {corr['type']} | Deprecated | "
        f"{trigger_type}<{threshold} | effectiveness={corr['effectiveness']:.2f} |\n"
    )
    if UPGRADE_LOG_FILE.exists():
        content = UPGRADE_LOG_FILE.read_text()
    else:
        content = "| Date | CorrectionID | From | To | Trigger | Evidence |\n|------|-------------|------|-----|---------|---------|\n"
    UPGRADE_LOG_FILE.write_text(content + log_row)


def cmd_root_cause_report():
    corrections = _parse_corrections()
    confirmed = [c for c in corrections if c["status"] == "Confirmed"]
    if not confirmed:
        print("(无Confirmed记录，无法分析)")
        return
    from collections import defaultdict
    by_cat = defaultdict(list)
    for c in confirmed:
        cat = c.get("root_cause_category") or "unknown"
        by_cat[cat].append(c)

    print("\n=== Root Cause Analytics ===")
    print(f"统计范围: {len(confirmed)} 条Confirmed记录\n")
    print(f"{'Category':<20} {'Count':>6} {'AvgEff':>8} {'AvgDelta':>10}")
    print("-" * 60)

    for cat in sorted(by_cat, key=lambda x: len(by_cat[x]), reverse=True):
        items = by_cat[cat]
        # Bugfix v4.2: use Bayesian mean for consistency
        avg_eff = sum(beta_eff_conf(c.get("success_count", 0), c.get("trigger_count", 0))[0]
                      for c in items) / len(items)
        # Bugfix v4.2: weight by ISO week to reduce stale-data bias
        recent_items = []
        for c in items:
            if c.get("date"):
                try:
                    d = datetime.strptime(c["date"][:10], "%Y-%m-%d")
                    if d.isocalendar()[1] == datetime.now().isocalendar()[1]:
                        recent_items.append(c)
                except ValueError:
                    pass
        if recent_items:
            avg_eff = (avg_eff * 0.7 +
                       sum(beta_eff_conf(c.get("success_count", 0), c.get("trigger_count", 0))[0]
                           for c in recent_items) / len(recent_items) * 0.3)
        avg_delta = sum(c.get("quality_delta", 0) for c in items) / len(items)
        print(f"{cat:<20} {len(items):>6} {avg_eff:>8.2f} {avg_delta:>+10.2f}")

    low_cats = [cat for cat, items in by_cat.items()
                if len(items) >= 3 and
                sum(beta_eff_conf(c.get("success_count", 0), c.get("trigger_count", 0))[0]
                    for c in items) / len(items) < 0.40]
    if low_cats:
        print(f"\n⚠ 低效根因类别 (eff<0.4, n≥3): {', '.join(low_cats)}")
        print("  建议: 检查这些类别的流程或知识缺口")


def cmd_recommend(topic: str = "", top_k: int = 5):
    corrections = _parse_corrections()
    reinfs = _parse_reinforcements()
    confirmed = [c for c in corrections if c["status"] == "Confirmed"]

    print(f"\n=== 推荐 (top {top_k}) ===\n")

    if confirmed:
        print(f"[Confirmed Patterns — {len(confirmed)} 条]")
        for c in sorted(confirmed, key=lambda x: x.get("effectiveness", 0), reverse=True)[:top_k]:
            bayes_mean, _, _ = beta_eff_conf(c.get("success_count", 0), c.get("trigger_count", 0))
            print(f"  [{c['type']}] {c['issue'][:60]}")
            print(f"    solution: {c['solution'][:60]}")
            print(f"    effectiveness={bayes_mean:.2f}, delta={c.get('quality_delta', 0):+.2f}")
            if c.get("root_cause_category"):
                print(f"    root_cause: [{c['root_cause_category']}] {c.get('root_cause', '')[:40]}")

    if reinfs:
        matched = reinfs
        if topic:
            matched = [r for r in reinfs
                       if topic.lower() in r.get("context", "").lower()
                       or topic.lower() in r.get("signal", "").lower()
                       or any(topic.lower() in t.lower() for t in r.get("tags", []))]
        print(f"\n[Reinforcements — {len(matched)} 条]")
        for r in sorted(matched, key=lambda x: x.get("confidence", 0), reverse=True)[:top_k]:
            print(f"  [R] {r.get('signal', 'N/A')[:60]}")
            print(f"    context: {r.get('context', '')[:60]}, "
                  f"confidence={r.get('confidence', 0):.2f}, n={r.get('success_count', 0)}")

    if not confirmed and not reinfs:
        print("  (暂无足够数据生成推荐)")


def cmd_memory(mtype: str = "all"):
    """v4.2: Unified query across all memory stores. Mimics v3.4 cmd_memory."""
    files: Dict[str, Path] = {
        "memory":       MEMORY_FILE,
        "corrections":  CORR_FILE,
        "patterns":     PATTERNS_FILE,
        "quality":      QUALITY_FILE,
        "reinforcements": REINF_FILE,
        "index":        INDEX_FILE,
    }

    # Also check domain files if they exist
    domain_files = {}
    for df in (SI / "domains").iterdir():
        if df.is_file() and df.suffix == ".md":
            domain_files[f"domain/{df.stem}"] = df

    all_files = {**files, **domain_files}

    if mtype != "all" and mtype in all_files:
        f = all_files[mtype]
        print(f.read_text() if f.exists() else "(不存在)")
    elif mtype != "all" and mtype not in all_files:
        print(f"(未知类型: {mtype})，可用: {', '.join(sorted(all_files.keys()))}")
    else:
        for name, f in sorted(all_files.items()):
            print(f"\n{'=' * 56}")
            print(f"# {name.upper()}")
            print(f"{'=' * 56}")
            print(f.read_text() if f.exists() else "(不存在)")


def cmd_search(query: str):
    print(f"\n=== 搜索: {query} ===\n")
    found = []
    files_to_search = [CORR_FILE, REINF_FILE, PATTERNS_FILE, QUALITY_FILE]
    for f in files_to_search:
        if not f.exists():
            continue
        content = f.read_text()
        if query.lower() not in content.lower():
            continue
        lines = [l for l in content.splitlines() if query.lower() in l.lower()]
        for l in lines[:8]:
            found.append(f"[{f.name}] {l.strip()}")
    if found:
        for m in found:
            print(m)
    else:
        print("(未找到匹配)")


def cmd_forget(query: str):
    print(f"\n=== Forget: {query} ===")
    count = 0
    for f in [CORR_FILE, REINF_FILE, PATTERNS_FILE]:
        if not f.exists():
            continue
        content = f.read_text()
        new_lines = [l for l in content.splitlines()
                     if query.lower() not in l.lower()]
        new_content = "\n".join(new_lines) + "\n"
        if new_content != content:
            backup_file(f)
            f.write_text(new_content)
            removed = len(content.splitlines()) - len(new_lines)
            print(f"  ✓ 从 {f.name} 移除 {removed} 行")
            count += removed
    print(f"\n共移除 {count} 条记录")


def cmd_status():
    ensure_headers()
    print("\n" + "=" * 54)
    print("  Hermes Self-Improving v4.2 — Status")
    print("=" * 54)

    files = {
        "corrections.md":       CORR_FILE,
        "reinforcements.md":    REINF_FILE,
        "upgrade-log.md":       UPGRADE_LOG_FILE,
        "reactivations.md":     REACT_FILE,
        "quality/scores.md":    QUALITY_FILE,
        "quality/patterns.md":  PATTERNS_FILE,
        "heartbeat-state.md":   HEARTBEAT_FILE,
        "thresholds.md":        THRESHOLDS_FILE,
        "bandit-state.md":      BANDIT_FILE,
        "reflection-log.md":    REFLECT_FILE,
    }
    for name, f in sorted(files.items()):
        s = "✓" if f.exists() else "✗"
        lines = f.read_text().count("\n") if f.exists() else 0
        print(f"  {s} {name:<28} {lines:>4} lines")

    corrections = _parse_corrections()
    if corrections:
        statuses: Dict[str, int] = {}
        for c in corrections:
            s = c["status"]
            statuses[s] = statuses.get(s, 0) + 1
        print("\n  Corrections by status:")
        for st, cnt in sorted(statuses.items()):
            print(f"    {st}: {cnt}")
        total_triggers = sum(c["trigger_count"] for c in corrections)
        total_success  = sum(min(c["success_count"], c["trigger_count"]) for c in corrections)
        if total_triggers > 0:
            avg_eff = total_success / total_triggers
            print(f"\n  Effectiveness: {avg_eff:.2f} ({total_success}/{total_triggers})")
            print(f"  Total: {len(corrections)} corrections")

    reinfs = _parse_reinforcements()
    if reinfs:
        high_conf = sum(1 for r in reinfs if r.get("confidence", 0) >= 0.9)
        total_suc = sum(r.get("success_count", 0) for r in reinfs)
        print(f"\n  Reinforcements: {len(reinfs)} signals, {total_suc} successes, {high_conf} high-confidence (≥0.9)")

    _print_thresholds()
    _print_metrics()
    print()


def _print_thresholds():
    print("\n  ── Tunable Thresholds ──")
    ur = UPGRADE_RULES["Emerging_to_Confirmed"]
    dr = UPGRADE_RULES["Confirmed_to_Deprecated"]
    print(f"  Emerging→Confirmed: trigger_count≥{ur['min_trigger_count']} AND eff≥{ur['min_effectiveness']}")
    print(f"  Confirmed→Deprecated: {dr['days_inactive']}天不活跃 OR eff<{dr['min_effectiveness']}")


def _get_week_scores() -> List[float]:
    """Return quality scores from the current ISO week only."""
    if not QUALITY_FILE.exists():
        return []
    content = QUALITY_FILE.read_text()
    rows = re.findall(r'(\d{4}-\d{2}-\d{2}).*\| ([\d.]+) \|', content)
    if not rows:
        return []
    current_week = datetime.now().isocalendar()[1]
    current_year = datetime.now().year
    scores = []
    for date_str, score_str in rows:
        try:
            d = datetime.strptime(date_str, "%Y-%m-%d")
            week, year = d.isocalendar()[1], d.year
            if week == current_week and year == current_year:
                scores.append(float(score_str))
        except ValueError:
            pass
    return scores

def _print_metrics():
    print("\n  ── Evolution Metrics ──")
    week_scores = _get_week_scores()
    if week_scores:
        avg = sum(week_scores) / len(week_scores)
        print(f"  本周质量分: {avg:.1f} ({len(week_scores)} 条, 目标 ≥ 7.5)")
    else:
        # Fallback to last 14 records if no current week data
        scores = _get_all_scores()
        if scores:
            avg = sum(scores) / len(scores)
            print(f"  (本周暂无数据) 最近 {len(scores)} 条均分: {avg:.1f}")
        else:
            print("  (no data)")

    corrections = _parse_corrections()
    confirmed = sum(1 for c in corrections if c["status"] == "Confirmed")
    deprecated = sum(1 for c in corrections if c["status"] == "Deprecated")
    if corrections:
        # Bugfix v4.2: denominator should be resolved corrections only (Confirmed + Deprecated),
        # not all corrections including Tentative/Emerging/Pending which haven't concluded.
        resolved = confirmed + deprecated
        conv = (confirmed / max(resolved, 1)) * 100
        print(f"  纠正转化率: {conv:.0f}%  (目标 ≥ 30%)")
        print(f"  Deprecated率: {deprecated}/{len(corrections)}")


def _get_all_scores() -> List[float]:
    """Return all quality scores (last 14 records for trend display)."""
    if not QUALITY_FILE.exists():
        return []
    content = QUALITY_FILE.read_text()
    rows = re.findall(r'\d{4}-\d{2}-\d{2}.*\| ([\d.]+) \|', content)
    if not rows:
        return []
    return [float(r) for r in rows[-14:]]


def _update_index():
    """v4.2: Auto-generate knowledge-base index showing HOT/WARM/COLD tiers.

    Written from heartbeat so the index stays fresh. Caches to index.md.
    Mimics v3.4 INDEX_FILE tracking.
    """
    corrections = _parse_corrections()
    reinfs = _parse_reinforcements()

    # Count by tier based on status
    hot = [c for c in corrections if c["status"] == "Confirmed"]
    warm = [c for c in corrections if c["status"] in ("Emerging", "Pending")]
    cold = [c for c in corrections if c["status"] == "Deprecated"]

    # Count patterns
    active_patterns = 0
    if PATTERNS_FILE.exists():
        content = PATTERNS_FILE.read_text()
        active_patterns = content.count("## 活跃模式 —")

    # Count high-confidence reinforcements
    high_conf_reinfs = sum(1 for r in reinfs if r.get("confidence", 0) >= 0.9)

    lines = [
        "# Memory Index\n",
        f"> 自动生成于 {ts()}（心跳更新）\n",
        "",
        "## 知识温度分层\n",
        "",
        f"| 层级 | 数量 | 说明 |\n",
        f"|------|------|------|\n",
        f"| 🔴 HOT (Confirmed) | {len(hot)} | 已验证有效的规则 |\n",
        f"| 🟡 WARM (Emerging/Pending) | {len(warm)} | 正在积累验证 |\n",
        f"| 🔵 COLD (Deprecated) | {len(cold)} | 已弃用但保留参考 |\n",
        "",
        "## 存储概览\n",
        "",
        f"| 文件 | 数量 | 路径 |\n",
        f"|------|------|------|\n",
        f"| Corrections | {len(corrections)} | self-improving/corrections.md |\n",
        f"| Reinforcements | {len(reinfs)} (+{high_conf_reinfs} 高置信) | self-improving/reinforcements.md |\n",
        f"| Active Patterns | {active_patterns} | self-improving/quality/patterns.md |\n",
        f"| Archive | {len(list(ARCHIVE_DIR.glob('*.md'))) if ARCHIVE_DIR.exists() else 0} | self-improving/archive/ |\n",
    ]

    # Add HOT tier examples
    if hot:
        lines.extend(["", "## HOT — Confirmed Patterns (Top 5)", ""])
        for c in sorted(hot, key=lambda x: x.get("effectiveness", 0), reverse=True)[:5]:
            eff = c.get("effectiveness", 0)
            lines.append(f"- [{c['type']}] {c['issue'][:50]} — effectiveness={eff:.2f}")

    INDEX_FILE.write_text("\n".join(lines) + "\n")


def _check_principle_alignment() -> List[str]:
    """v4.2: Check if corrections show signs of principle drift.

    Returns a list of issues if user corrections dominate, suggesting
    the agent isn't self-improving fast enough.
    Mimics v3.4 PALIGN_FILE tracking.
    """
    issues: List[str] = []
    corrections = _parse_corrections()
    if len(corrections) > 5:
        user_corrections = sum(1 for c in corrections if c.get("source") == "user")
        total = len(corrections)
        user_ratio = user_corrections / total
        if user_ratio > 0.6:
            threshold_pct = int(user_ratio * 100)
            msg = f"原则偏移: user_corrections={threshold_pct}% (>60%)"
            issues.append(msg)
            # Persist to PALIGN_FILE
            entry = f"| {ts()} | {user_ratio:.2f} | {user_corrections}/{total} | {msg} |\n"
            if PALIGN_FILE.exists():
                content = PALIGN_FILE.read_text()
            else:
                content = "| Date | UserRatio | Count | Note |\n|------|-----------|-------|------|\n"
            PALIGN_FILE.write_text(content + entry)
    return issues


def cmd_heartbeat():
    print("\n=== Heartbeat v4.2 — Self-Check ===\n")
    ensure_headers()
    issues: List[str] = []

    backup_file(CORR_FILE)

    # Check pending corrections
    corrections = _parse_corrections()
    pending = [c for c in corrections if c["status"] in ("Pending", "Tentative", "Emerging")]
    if pending:
        issues.append(f"待处理纠正: {len(pending)} 条")
        for p in pending[-3:]:
            print(f"  ! [{p['type']}] {p['issue'][:60]}")

    # Bugfix v4.2: Process ALL Emerging corrections in one heartbeat session.
    # The v4.1 "only 1 per tick" was overly conservative — each Emerging
    # correction is a distinct rule hitting a SHARED bandit arm, so one
    # correction's trial does affect the UCB for others. However, we still
    # need to avoid re-processing the SAME correction multiple times per tick
    # (if it somehow appears twice in the list). Use a set of already-processed
    # UUIDs to dedupe within this heartbeat.
    processed_uuids: set = set()
    for i, c in enumerate(corrections):
        if c["status"] == "Emerging" and c.get("uuid") not in processed_uuids:
            _check_upgrade_bandit(c, i)
            processed_uuids.add(c.get("uuid"))
    _save_corrections(corrections)

    # Auto-deprecate stale rules
    deprecated_count = _check_deprecations()
    if deprecated_count:
        issues.append(f"自动弃用: {deprecated_count} 条")

    # Reactivation check
    react_issues = _check_reactivation()
    if react_issues:
        issues.extend(react_issues)

    # Low quality trend — use ISO week filtered scores
    week_scores = _get_week_scores()
    if week_scores and sum(week_scores) / len(week_scores) < 7:
        issues.append(f"本周质量分偏低: {week_scores[-1]:.1f}")
    elif not week_scores:
        # Fallback to last 5 records
        scores = _get_all_scores()
        if len(scores) >= 5 and sum(scores[-5:]) / 5 < 7:
            issues.append(f"最近质量分偏低: {scores[-1]:.1f}")

    # Upgrade trend
    _show_upgrade_trend()

    # ── FIX: Heartbeat state now uses atomic rewrite ──────────────────────────
    state_content = (
        "# Heartbeat State\n\n"
        f"## 上次检查\n"
        f"- 时间: {ts()}\n"
        f"- 状态: {'ISSUES' if issues else 'HEARTBEAT_OK'}\n\n"
        f"## 待处理项\n"
    )
    if issues:
        state_content += "- " + "\n- ".join(issues) + "\n"
    else:
        state_content += "- 无\n"
    HEARTBEAT_FILE.write_text(state_content)

    if not issues:
        print("  ✓ HEARTBEAT_OK — 无待处理项")
    else:
        print(f"\n  待处理: {', '.join(issues)}")

    _decay_old_rules()

    # v4.2: Update knowledge-base index
    _update_index()

    # v4.2: Check principle alignment
    pa_issues = _check_principle_alignment()
    if pa_issues:
        issues.extend(pa_issues)

    # v4.2: Fix — return must be LAST, after all side-effects
    return issues


def _show_upgrade_trend():
    if not UPGRADE_LOG_FILE.exists():
        return
    content = UPGRADE_LOG_FILE.read_text()
    lines = content.splitlines()
    today = datetime.now()
    recent_upgrades = recent_deprecations = 0
    for line in lines:
        if "---" in line or "Date |" in line:
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) < 5:
            continue
        try:
            d = datetime.strptime(parts[1].strip(), "%Y-%m-%d %H:%M")
            if (today - d).days > 7:
                continue
            if "Confirmed" in parts[4]:
                recent_upgrades += 1
            elif "Deprecated" in parts[4]:
                recent_deprecations += 1
        except ValueError:
            continue
    if recent_upgrades or recent_deprecations:
        print(f"  ↑ 7天内升级: {recent_upgrades}, 弃用: {recent_deprecations}")


def _check_reactivation() -> List[str]:
    issues = []
    if not ARCHIVE_DIR.exists():
        return issues
    corrections = _parse_corrections()
    current_issues = [c["issue"].lower() for c in corrections if c["status"] != "Confirmed"]
    reactivations = load_yaml(REACT_FILE)

    for arch_file in ARCHIVE_DIR.iterdir():
        if not arch_file.is_file():
            continue
        content = arch_file.read_text().lower()
        for issue in current_issues:
            words = issue.split()
            if len(words) < 2:
                continue
            match_count = sum(1 for w in words if w in content)
            similarity = match_count / len(words)
            if similarity >= 0.5:
                already = any(r.get("archive_id") == arch_file.name and
                             r.get("trigger_issue") == issue for r in reactivations)
                if not already:
                    new_id = next_react_id()
                    reactivations.append({
                        "id":                new_id,
                        "archive_id":        arch_file.name,
                        "trigger_issue":     issue,
                        "similarity":        round(similarity, 2),
                        "original_date":     date_str(),
                        "original_cause":   "(见归档文件)",
                        "original_solution": "(见归档文件)",
                        "reactivation_date": date_str(),
                        "status":            "pending",
                        "review_note":       None,
                    })
                    print(f"\n  [Reactivation] 检测到相似问题: {issue[:50]}")
                    print(f"    归档文件: {arch_file.name}, similarity={similarity:.2f}")
                    issues.append(f"再激活待审阅: {issue[:30]}...")

    if reactivations:
        save_yaml(REACT_FILE, reactivations)
    return issues


def _decay_old_rules():
    """Archive patterns older than 90 days."""
    if not PATTERNS_FILE.exists():
        return
    content = PATTERNS_FILE.read_text()
    now = datetime.now()
    sections = re.split(r'(?=^## )', content, flags=re.MULTILINE)
    kept = []
    decayed = 0

    for sec in sections:
        if not sec.strip():
            continue
        dates = re.findall(r'\d{4}-\d{2}-\d{2}', sec)
        if dates:
            last_date = max(dates)
            try:
                d = datetime.strptime(last_date, "%Y-%m-%d")
                if (now - d).days > 90:
                    # Extract safe section name
                    first_line = sec.split('\n', 1)[0] if sec else "unnamed"
                    name = first_line.lstrip('#').strip()[:40]
                    arch_name = f"{name}_{date_str()}.md".replace("/", "_")
                    (ARCHIVE_DIR / arch_name).write_text(sec)
                    print(f"  [*] 归档 (90+ days): {name}")
                    decayed += 1
                    continue
            except ValueError:
                pass
        kept.append(sec)

    if kept:
        PATTERNS_FILE.write_text("\n".join(kept) + "\n")


def cmd_reinforce_list():
    reinfs = _parse_reinforcements()
    if not reinfs:
        print("(无强化记录)")
        return
    print(f"\n=== Reinforcements ({len(reinfs)} signals) ===\n")
    for r in sorted(reinfs, key=lambda x: x.get("confidence", 0), reverse=True):
        conf = r.get("confidence", 0)
        bar = "█" * int(conf * 10) + "░" * (10 - int(conf * 10))
        print(f"  [{bar}] {conf:.2f} | {r.get('signal', 'N/A')[:60]}")
        print(f"          n={r.get('success_count',0)}, last={r.get('last_success','-')}, "
              f"context={r.get('context','-')}, tags={r.get('tags',[])}")


def cmd_reactivate_list():
    reactivations = load_yaml(REACT_FILE)
    pending = [r for r in reactivations if r.get("status") == "pending"]
    if not pending:
        print("(无待审阅的再激活)")
        return
    print(f"\n=== Reactivations ({len(pending)} pending) ===\n")
    for r in pending:
        print(f"  [{r['id']}] {r['trigger_issue'][:50]}")
        print(f"    archive: {r['archive_id']}, similarity={r['similarity']}, date={r['reactivation_date']}")


def cmd_report(weekly: bool = False):
    if weekly:
        _generate_weekly_report()
        print("周报已生成: self-improving/evolution-log/weekly.md")
    else:
        cmd_status()


def _generate_weekly_report():
    num = datetime.now().isocalendar()[1]
    corrections = _parse_corrections()
    reinfs = _parse_reinforcements()
    lines = [
        f"# 周度进化报告 — 第 {num} 周 ({date_str()})",
        "",
        "## 任务统计",
    ]
    if QUALITY_FILE.exists():
        content = QUALITY_FILE.read_text()
        rows = re.findall(r'\d{4}-\d{2}-\d{2}.*\| ([\d.]+) \|', content)
        if rows:
            scores = [float(r) for r in rows]
            lines.append(f"- 总任务数: {len(scores)}")
            lines.append(f"- 平均质量分: {sum(scores)/len(scores):.1f}/10")
    lines.extend([
        "",
        "## 纠正分析",
        f"- 总纠正数: {len(corrections)}",
        f"- Emerging/Pending: {sum(1 for c in corrections if c['status'] in ('Emerging','Pending'))}",
        f"- Confirmed: {sum(1 for c in corrections if c['status'] == 'Confirmed')}",
        f"- Deprecated: {sum(1 for c in corrections if c['status'] == 'Deprecated')}",
        "",
        "## 正向强化",
        f"- 总强化信号: {len(reinfs)}",
        f"- 高置信度 (>0.9): {sum(1 for r in reinfs if r.get('confidence',0) >= 0.9)}",
        "",
        "## 待改进项",
        "- ",
        "",
        "## 下周进化目标",
        "- ",
    ])
    WEEKLY_FILE.write_text("\n".join(lines) + "\n")


def cmd_tune_thresholds(apply: bool = False):
    """Analyze APPLY records (not Confirmed results) to find optimal thresholds.
    Bugfix v4.0: previously analyzed Confirmed status which is circular.
    """
    print("\n=== Threshold Tuning — 数据驱动的阈值优化 ===\n")
    corrections = _parse_corrections()
    if len(corrections) < 10:
        print("(数据不足，需要至少 10 条纠正记录)")
        return

    # v4.0: analyze all apply events, regardless of current status
    # This avoids circular bias of using "is Confirmed" as both input and target
    candidates = []
    for tc in range(2, 15):
        for eff_needed in [0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95]:
            # Count how many would upgrade under this threshold
            would_upgrade = [
                c for c in corrections
                if c["trigger_count"] >= tc and c["effectiveness"] >= eff_needed
                and c["status"] in ("Emerging", "Pending")
            ]
            # Precision: among those that were in Emerging/Pending and would upgrade,
            # how many eventually stayed Confirmed (not Deprecated)?
            still_active = sum(1 for c in would_upgrade if c["status"] == "Confirmed")
            prec = still_active / len(would_upgrade) if would_upgrade else 0
            candidates.append((tc, eff_needed, len(would_upgrade), prec))

    if not candidates:
        print("(无法生成候选，数据分布不足以分析)")
        return

    best = max(candidates, key=lambda x: x[2] * x[3])
    print(f"分析样本: {len(corrections)} 条纠正, "
          f"{sum(1 for c in corrections if c['status'] in ('Emerging','Pending'))} Emerging/Pending")

    ur = UPGRADE_RULES["Emerging_to_Confirmed"]
    print(f"\n当前阈值: trigger_count≥{ur['min_trigger_count']}, effectiveness≥{ur['min_effectiveness']}")
    print(f"数据推荐: trigger_count≥{best[0]}, effectiveness≥{best[1]}")
    print(f"  → 预期升级: {best[2]} 条, 维持率: {best[3]:.0%}")

    top5 = sorted(candidates, key=lambda x: x[2] * x[3], reverse=True)[:5]
    print(f"\nTop-5 候选配置:")
    for tc, eff, cnt, prec in top5:
        print(f"  trigger_count≥{tc}, eff≥{eff}: {cnt} upgrades, {prec:.0%} sustained")

    if apply:
        _do_apply_thresholds(best[0], best[1], best[2], best[3])
    else:
        print(f"\n[?] 应用数据推荐?")
        print(f"   运行: python self_improving.py tune-thresholds --apply")


def _do_apply_thresholds(new_tc: int, new_eff: float, upgraded_count: int, sustained_prec: float):
    old_tc = UPGRADE_RULES["Emerging_to_Confirmed"]["min_trigger_count"]
    old_eff = UPGRADE_RULES["Emerging_to_Confirmed"]["min_effectiveness"]
    UPGRADE_RULES["Emerging_to_Confirmed"]["min_trigger_count"] = new_tc
    UPGRADE_RULES["Emerging_to_Confirmed"]["min_effectiveness"] = new_eff

    log = (
        f"| {ts()} | threshold_tune | trigger_count: {old_tc}→{new_tc}, "
        f"effectiveness: {old_eff}→{new_eff} | data_driven | "
        f"upgraded={upgraded_count}, sustained={sustained_prec:.0%} |\n"
    )
    if THRESHOLDS_FILE.exists():
        content = THRESHOLDS_FILE.read_text()
    else:
        content = "| Date | Event | OldValue | NewValue | Reason |\n|------|-------|----------|---------|--------|\n"
    THRESHOLDS_FILE.write_text(content + log)

    print(f"[TUNED] threshold updated: trigger_count {old_tc}→{new_tc}, "
          f"effectiveness {old_eff}→{new_eff}")


def cmd_sanity():
    """Sanity check — verify all files are readable and consistent."""
    print("\n=== Sanity Check v4.2 ===\n")
    issues = []

    # Check corrections parseable
    corrections = _parse_corrections()
    uuid_count = sum(1 for c in corrections if c.get("uuid"))
    print(f"  corrections.md: {len(corrections)} rows, {uuid_count} with UUID")
    if len(corrections) != uuid_count and corrections:
        issues.append(f"  ⚠ {len(corrections) - uuid_count} rows without UUID")

    # Check reinforcements parseable
    reinfs = _parse_reinforcements()
    print(f"  reinforcements.md: {len(reinfs)} signals")

    # Check bandit file
    if BANDIT_FILE.exists():
        content = BANDIT_FILE.read_text()
        arm_count = content.count("| tc")
        print(f"  bandit-state.md: {arm_count} arms")
    else:
        print("  bandit-state.md: (not created yet)")

    # Check heartbeat state is not bloated
    if HEARTBEAT_FILE.exists():
        lines = HEARTBEAT_FILE.read_text().count("\n")
        print(f"  heartbeat-state.md: {lines} lines")
        if lines > 20:
            issues.append(f"  ⚠ heartbeat-state.md has {lines} lines — may be appending incorrectly")

    # Check corrections effectiveness consistency
    bad_eff = [
        c for c in corrections
        if c["trigger_count"] > 0 and c["effectiveness"] > 1.0
    ]
    if bad_eff:
        issues.append(f"  ⚠ {len(bad_eff)} corrections with effectiveness > 1.0")
    else:
        print(f"  effectiveness checks: {len(corrections)} OK")

    # Check backup count
    if BACKUP_DIR.exists():
        baks = list(BACKUP_DIR.glob("corrections.md.*.bak"))
        print(f"  backups: {len(baks)} corrections.md backups")
        if len(baks) > 15:
            issues.append(f"  ⚠ {len(baks)} backups (max 10 configured, consider cleanup)")

    # Check archive size
    if ARCHIVE_DIR.exists():
        arch_files = list(ARCHIVE_DIR.glob("*.md"))
        print(f"  archive: {len(arch_files)} archived files")

    if issues:
        print("\nIssues found:")
        for issue in issues:
            print(issue)
    else:
        print("\n  ✓ All checks passed")


def log_trigger(trigger: str, ptype: str, details: str):
    ensure_headers()
    row = f"| {ts()} | {trigger} | {ptype} | {details} |\n"
    if TRIGGERS_FILE.exists():
        content = TRIGGERS_FILE.read_text()
    else:
        content = "| Date | Trigger | Type | Details |\n|------|---------|------|-----------|\n"
    TRIGGERS_FILE.write_text(content + row)


def _record_pattern(entry: str):
    """Write to the Active Patterns section in both patterns.md and memory.md.

    Bugfix v4.1: previously wrote only to quality/patterns.md, leaving
    memory.md's 活跃模式 section permanently empty (double-storage bug).
    """
    ensure_headers()
    content = PATTERNS_FILE.read_text()
    # Always append after the "活跃模式" section marker
    if "## 活跃模式" in content:
        lines = content.splitlines()
        insert_at = None
        in_active = False
        for i, line in enumerate(lines):
            if "## 活跃模式" in line:
                in_active = True
                continue
            if in_active and line.startswith("## "):
                insert_at = i
                break
        if insert_at:
            lines.insert(insert_at - 1, entry.strip())
        else:
            lines.append(entry.strip())
        PATTERNS_FILE.write_text("\n".join(lines) + "\n")
    else:
        PATTERNS_FILE.write_text(content + entry + "\n")

    # Bugfix v4.1: sync to memory.md 活跃模式 section
    if MEMORY_FILE.exists():
        mem_content = MEMORY_FILE.read_text()
        # Check if entry already exists (avoid duplicates)
        entry_key = entry.strip().split("\n")[0]  # e.g. "## 活跃模式 — 任务名"
        if entry_key not in mem_content:
            lines = mem_content.splitlines()
            insert_at = None
            in_active = False
            for i, line in enumerate(lines):
                if "## 活跃模式" in line:
                    in_active = True
                    continue
                if in_active and line.startswith("## "):
                    insert_at = i
                    break
            if insert_at:
                lines.insert(insert_at - 1, entry.strip())
            else:
                lines.append(entry.strip())
            MEMORY_FILE.write_text("\n".join(lines) + "\n")


def _reflect_quick():
    print("\n=== 快速自省 ===")
    print("1. 我有没有'说完就忘'的承诺？")
    print("2. 我有没有重复犯错？")
    print("3. 我的回答质量如何？")
    corrections = _parse_corrections()
    pending = sum(1 for c in corrections if c["status"] in ("Pending", "Emerging"))
    if pending:
        print(f"\n! 有 {pending} 条待处理纠正")


def _reflect_deep():
    lenses = [
        ("苏格拉底",     "我真的确定吗？"),
        ("斯多葛",       "我能控制什么？"),
        ("奥卡姆剃刀",   "能更简单吗？"),
        ("第一性原理",   "本质是什么？"),
        ("反脆弱",       "失败让我更强吗？"),
        ("美德伦理",     "我体现了理想人格吗？"),
    ]
    topics = ["AI agent 2026", "decision making bias", "agent framework news"]
    lens  = random.choice(lenses)
    topic = random.choice(topics)

    corrections = _parse_corrections()
    reinfs = _parse_reinforcements()
    corr_count = len(corrections)
    reinf_count = len(reinfs)

    avg_score = 0.0
    if QUALITY_FILE.exists():
        content = QUALITY_FILE.read_text()
        rows = re.findall(r'\d{4}-\d{2}-\d{2}.*\| ([\d.]+) \|', content)
        if rows:
            scores = [float(r) for r in rows]
            avg_score = sum(scores) / len(scores) if scores else 0.0

    insights = []
    actions = []
    if corr_count == 0:
        insights.append("本周无纠正记录，说明执行顺畅")
        actions.append("继续保持")
    else:
        insights.append(f"本周收到 {corr_count} 条纠正，需关注模式")
        actions.append("分析纠正根因")

    if avg_score >= 7.5:
        insights.append(f"周均质量分 {avg_score:.1f}，超过目标")
        actions.append("识别可复用模式")
    else:
        insights.append(f"周均质量分 {avg_score:.1f}，未达目标")
        actions.append("定位最低分维度改进")

    if reinf_count > 0:
        insights.append(f"收到 {reinf_count} 条正向强化")
        actions.append("提炼高效行为模式")

    key_insight = "; ".join(insights)
    action = "; ".join(actions)

    print("\n=== 深度自省 ===")
    print(f"哲学透镜: 【{lens[0]}】— {lens[1]}")
    print(f"探索话题: {topic}")
    print(f"\n关键洞察: {key_insight}")
    print(f"行动项: {action}")
    print("\n自省问题:")
    for q in ["这个信息我之前知道吗？",
              "这个信息对我的用户有价值吗？",
              "我应该基于这个信息做什么改变？"]:
        print(f"  • {q}")

    # Persist to REFLECT_FILE only — do NOT call cmd_heartbeat() here.
    # Bugfix v4.1: heartbeat and reflection serve different purposes.
    # Chaining them creates two competing write operations on heartbeat-state.md
    # and mixes reflection content into a health-check file.
    # Heartbeat runs independently via cron; reflection stands alone.
    ensure_headers()
    row = f"| {ts()} | {lens[0]} | {topic} | {key_insight} | {action} |\n"
    if REFLECT_FILE.exists():
        content = REFLECT_FILE.read_text()
    else:
        content = "| Date | Lens | Topic | KeyInsight | Action |\n|------|------|-------|------------|--------|\n"
    REFLECT_FILE.write_text(content.rstrip() + "\n" + row)


# ─── Main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Hermes Self-Improving Engine v4.2")
    sub = parser.add_subparsers(dest="cmd")

    p = sub.add_parser("score", help="Record quality score")
    p.add_argument("task"); p.add_argument("--accuracy", type=int, default=5)
    p.add_argument("--completeness", type=int, default=5)
    p.add_argument("--efficiency", type=int, default=5)
    p.add_argument("--satisfaction", type=int, default=5)
    p.add_argument("--reusability", type=int, default=5)

    p = sub.add_parser("correct", help="Record a correction")
    p.add_argument("wrong"); p.add_argument("correct"); p.add_argument("source")
    p.add_argument("--type",  choices=CORRECTION_TYPES,  default="Other")
    p.add_argument("--scope", choices=CORRECTION_SCOPES, default="Global")
    p.add_argument("--root-cause", default="")
    p.add_argument("--root-cause-category", choices=ROOT_CAUSE_CATEGORIES, default="")

    p = sub.add_parser("reinforce", help="Record a positive reinforcement")
    p.add_argument("signal"); p.add_argument("--context", default=""); p.add_argument("--tags", default="")

    p = sub.add_parser("apply", help="Apply a correction and track effectiveness")
    p.add_argument("correction_id")
    p.add_argument("--pre-score", type=float, default=None)
    p.add_argument("--post-score", type=float, default=None)
    p.add_argument("--quality-delta", type=float, default=None)
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("deprecate", help="Mark a correction as Deprecated")
    p.add_argument("correction_id"); p.add_argument("--reason", default="")

    p = sub.add_parser("tune-thresholds", help="Analyze and apply optimal thresholds")
    p.add_argument("--apply", action="store_true")

    p = sub.add_parser("search", help="Search memory")
    p.add_argument("query", nargs="+")
    p = sub.add_parser("forget", help="Forget a topic")
    p.add_argument("query", nargs="+")

    sub.add_parser("status", help="Show status dashboard")
    sub.add_parser("heartbeat", help="Run heartbeat self-check")
    sub.add_parser("sanity", help="Run integrity self-check")  # NEW v4.0
    p = sub.add_parser("report", help="Generate report")
    p.add_argument("--weekly", action="store_true")

    p = sub.add_parser("reactivate", help="Manage reactivations")
    p.add_argument("id", nargs="?", default="")
    p.add_argument("--list", action="store_true")
    p.add_argument("--accept", action="store_true")
    p.add_argument("--dismiss", action="store_true")
    p.add_argument("--note", default="")

    p = sub.add_parser("reflect", help="Self-reflection")
    p.add_argument("--deep", action="store_true")
    p.add_argument("--weekly", action="store_true")

    p = sub.add_parser("recommend", help="Recommend applicable corrections")
    p.add_argument("topic", nargs="?", default="")
    p.add_argument("--top-k", type=int, default=5)

    sub.add_parser("root-cause", help="Root Cause Analytics")
    sub.add_parser("reinforce-list", help="List all reinforcements")
    p = sub.add_parser("memory", help="Show memory content (v4.2)")
    p.add_argument("--type", default="all")

    args = parser.parse_args()

    if not args.cmd:
        parser.print_help()
        return

    if args.cmd == "score":
        t = cmd_score(args.task, args.accuracy, args.completeness,
                      args.efficiency, args.satisfaction, args.reusability)
        print(f"总分: {t:.1f}/10")

    elif args.cmd == "correct":
        cmd_correct(args.wrong, args.correct, args.source, args.type, args.scope,
                    args.root_cause, args.root_cause_category)

    elif args.cmd == "reinforce":
        cmd_reinforce(args.signal, args.context, args.tags)

    elif args.cmd == "reinforce-list":
        cmd_reinforce_list()

    elif args.cmd == "apply":
        cmd_apply(args.correction_id, args.pre_score, args.post_score,
                  args.quality_delta, False, args.dry_run)

    elif args.cmd == "recommend":
        cmd_recommend(args.topic, args.top_k)

    elif args.cmd == "root-cause":
        cmd_root_cause_report()

    elif args.cmd == "deprecate":
        cmd_deprecate(args.correction_id, args.reason)

    elif args.cmd == "tune-thresholds":
        cmd_tune_thresholds(apply=args.apply)

    elif args.cmd == "search":
        cmd_search(" ".join(args.query))

    elif args.cmd == "forget":
        cmd_forget(" ".join(args.query))

    elif args.cmd == "status":
        cmd_status()

    elif args.cmd == "heartbeat":
        cmd_heartbeat()

    elif args.cmd == "sanity":
        cmd_sanity()

    elif args.cmd == "report":
        cmd_report(weekly=args.weekly)

    elif args.cmd == "reflect":
        if args.weekly:
            _generate_weekly_report()
            print("周报已生成: self-improving/evolution-log/weekly.md")
        elif args.deep:
            _reflect_deep()
        else:
            _reflect_quick()

    elif args.cmd == "reactivate":
        if args.list:
            cmd_reactivate_list()
        elif args.id:
            reactivations = load_yaml(REACT_FILE)
            for r in reactivations:
                if r.get("id") == args.id:
                    if args.accept:
                        r["status"] = "reapplied"
                        r["review_note"] = args.note or "reapplied"
                        print(f"[R] {args.id} 已重新应用")
                    elif args.dismiss:
                        r["status"] = "dismissed"
                        r["review_note"] = args.note or "dismissed"
                        print(f"[D] {args.id} 已忽略")
                    else:
                        print(f"[?] 未指定 --accept 或 --dismiss")
                    save_yaml(REACT_FILE, reactivations)
                    return
            print(f"[!] 未找到: {args.id}")
        else:
            cmd_reactivate_list()

    elif args.cmd == "memory":
        cmd_memory(args.type)


if __name__ == "__main__":
    main()
