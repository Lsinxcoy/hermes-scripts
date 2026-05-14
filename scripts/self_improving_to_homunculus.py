#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════╗
║  Self-Improving → Homunculus 本能生成桥                         ║
║  将 Self-Improving 的纠正（corrections.md）转换为新本能           ║
║  Self-Improving积累"纠正" → Homunculus吸收为"本能"               ║
╚══════════════════════════════════════════════════════════════════╝
闭环: corrections积累 → 本能生成 → 下次同类任务直接走本能
"""
import sys
import json
import re
import sqlite3
import logging
from datetime import datetime
from pathlib import Path

LOG_FILE = Path.home() / ".hermes/logs/instinct_generator.log"
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(LOG_FILE), logging.StreamHandler()]
)
logger = logging.getLogger(__name__)

HERMES_DIR = Path.home() / ".hermes"
CORRECTIONS_PATH = HERMES_DIR / "hermes-agent" / "agent" / "corrections.md"
HOMUNCULUS_DIR = HERMES_DIR / "homunculus"
INSTINCTS_PERSONAL = HOMUNCULUS_DIR / "instincts" / "personal"
PROCESSED_LOG = HERMES_DIR / ".hermes" / "processed_corrections.json"


# ── 从 corrections.md 解析纠正 ──────────────────────────────────────
def parse_corrections(path: Path):
    """解析 corrections.md，返回纠正列表"""
    if not path.exists():
        return []

    content = path.read_text(encoding="utf-8")
    entries = []
    blocks = re.split(r'\n---+\n', content)

    for block in blocks:
        block = block.strip()
        if not block or "---" in block[:10]:
            continue

        entry = {}
        # 提取 uuid
        m = re.search(r'UUID:\s*([a-f0-9-]{36})', block)
        if m:
            entry["uuid"] = m.group(1)

        # 提取 domain
        m = re.search(r'Domain:\s*(\w+)', block)
        if m:
            entry["domain"] = m.group(1)

        # 提取 wrong
        m = re.search(r'Wrong:\s*(.+)', block, re.DOTALL)
        if m:
            entry["wrong"] = m.group(1).strip()[:200]

        # 提取 correct
        m = re.search(r'Correct:\s*(.+)', block, re.DOTALL)
        if m:
            entry["correct"] = m.group(1).strip()[:200]

        # 提取 timestamp
        m = re.search(r'Timestamp:\s*(.+)', block)
        if m:
            entry["timestamp"] = m.group(1).strip()

        if entry.get("uuid") and entry.get("wrong") and entry.get("correct"):
            entries.append(entry)

    return entries


def load_processed():
    """加载已处理的纠正 UUID 列表"""
    if PROCESSED_LOG.exists():
        try:
            return set(json.loads(PROCESSED_LOG.read_text()))
        except Exception:
            pass
    return set()


def save_processed(uuids: set):
    """保存已处理的纠正 UUID"""
    PROCESSED_LOG.parent.mkdir(parents=True, exist_ok=True)
    PROCESSED_LOG.write_text(json.dumps(list(uuids), ensure_ascii=False))


# ── 纠正 → 本能转换 ─────────────────────────────────────────────────
def correction_to_instinct(correction: dict) -> dict:
    """
    将纠正转换为本能格式

    本能文件格式 (.md):
    ---
    id: {uuid[:16]}
    trigger: {trigger_phrase}
    confidence: 0.65
    domain: {domain}
    source: self_improving_correction
    scope: global
    ---

    # {title}

    ## When
    {wrong场景描述}

    ## Action
    {correct做法}

    ## Evidence
    - 来源: Self-Improving correction
    - UUID: {uuid}
    """
    uuid = correction.get("uuid", "unknown")[:16]
    domain = correction.get("domain", "general")
    wrong = correction.get("wrong", "")
    correct = correction.get("correct", "")

    # 提取触发词（从 wrong 中提取关键词）
    trigger = _extract_trigger(wrong)

    # 生成本能 ID
    instinct_id = f"correction_{domain}_{uuid}"

    # 构建文件名
    filename = f"{instinct_id}.md"

    # 生成内容
    title = f"本能: {domain}纠正 — {trigger[:30]}"
    content = f"""---
id: {instinct_id}
trigger: {trigger}
confidence: 0.65
domain: {domain}
source: self_improving_correction
scope: global
---

# {title}

## When
{wrong[:200]}

## Action
{correct[:200]}

## Evidence
- 来源: Self-Improving correction
- UUID: {correction.get('uuid', 'unknown')}
- Timestamp: {correction.get('timestamp', 'unknown')}
- 置信度: 0.65 (新本能，下调，待验证后提升)
"""

    return {
        "id": instinct_id,
        "filename": filename,
        "content": content,
        "trigger": trigger,
        "domain": domain,
    }


def _extract_trigger(wrong: str) -> str:
    """从 wrong 描述中提取触发词"""
    wrong_lower = wrong.lower()

    triggers = [
        ("文件", "操作文件时"),
        ("搜索", "搜索时优先用 search_files"),
        ("终端", "终端命令加 rtk 前缀"),
        ("skill", "skill 调用时"),
        ("bug", "修复bug时"),
        ("调试", "调试时"),
        ("编辑", "编辑文件时"),
        ("路径", "处理路径时"),
        ("错误", "处理错误时"),
        ("配置", "配置系统时"),
    ]

    for keyword, phrase in triggers:
        if keyword in wrong_lower:
            return phrase

    # 默认：从开头取关键词
    words = wrong.split()[:3]
    return " ".join(words[:2]) if words else "一般操作"


# ── 保存本能文件 ───────────────────────────────────────────────────
def save_instinct(instinct: dict) -> Path:
    """保存本能到 Homunculus 目录"""
    INSTINCTS_PERSONAL.mkdir(parents=True, exist_ok=True)
    path = INSTINCTS_PERSONAL / instinct["filename"]

    # 避免重复写入相同内容
    if path.exists():
        existing = path.read_text(encoding="utf-8")
        if existing == instinct["content"]:
            logger.info(f"Skipping (identical): {path.name}")
            return path

    path.write_text(instinct["content"], encoding="utf-8")
    logger.info(f"Saved instinct: {path.name}")
    return path


# ── 通知 Homunculus ────────────────────────────────────────────────
def notify_homunculus(instinct_id: str, correction: dict):
    """通知 Homunculus 有新本能"""
    # 更新 instinct_triggers.jsonl
    triggers_file = HOMUNCULUS_DIR / "instinct_triggers.jsonl"
    trigger_entry = {
        "instinct_id": instinct_id,
        "type": "self_improving_correction",
        "source_correction_uuid": correction.get("uuid"),
        "domain": correction.get("domain", "general"),
        "confidence": 0.65,
        "timestamp": datetime.now().isoformat(),
    }
    with open(triggers_file, "a", encoding="utf-8") as f:
        f.write(json.dumps(trigger_entry, ensure_ascii=False) + "\n")


# ── 主流程 ─────────────────────────────────────────────────────────
def run():
    logger.info("=" * 60)
    logger.info("Self-Improving → Homunculus Bridge")
    logger.info("=" * 60)

    corrections = parse_corrections(CORRECTIONS_PATH)
    logger.info(f"Found {len(corrections)} corrections in corrections.md")

    if not corrections:
        logger.info("No corrections found.")
        return {"instincts_created": 0}

    processed = load_processed()
    new_corrections = [c for c in corrections if c.get("uuid") not in processed]
    logger.info(f"New corrections since last run: {len(new_corrections)}")

    if not new_corrections:
        logger.info("No new corrections to process.")
        return {"instincts_created": 0}

    created = []
    for corr in new_corrections:
        instinct = correction_to_instinct(corr)
        path = save_instinct(instinct)
        notify_homunculus(instinct["id"], corr)
        created.append(instinct["id"])
        processed.add(corr.get("uuid", ""))

    save_processed(processed)

    logger.info(f"Created {len(created)} new instincts:")
    for i in created:
        logger.info(f"  + {i}")

    return {"instincts_created": len(created), "instinct_ids": created}


if __name__ == "__main__":
    result = run()
    logger.info(f"Result: {result}")
    sys.exit(0)
