#!/usr/bin/env python3
"""
SkillClaw Auto-Feedback Bridge (Hermes-native)

直接从 Hermes session 文件（~/.hermes/sessions/）推导 skill 质量反馈。
无需用户反馈、无需 dashboard server 正常工作。

信号来源：
  1. skill_view / skill_manage / skills_list 工具调用 → skill 被使用
  2. 会话错误率 → 评估 skill 有效性
     - 工具结果含 "error"/"failed"/"Traceback" → session 质量低
     - 最终回复含 "完成"/"✓"/"成功" → session 质量高
  3. 工具调用成功率

阈值：
  skill_avg > 0.3  → positive
  skill_avg < -0.3 → negative
  otherwise        → neutral

效果分 = positive_sessions / total_sessions_for_this_skill
"""

import json
import sqlite3
import re
from pathlib import Path
from datetime import datetime, timezone

DB_PATH = Path.home() / ".skillclaw" / "dashboard.db"
SESSION_DIR = Path.home() / ".hermes" / "sessions"
LOG_PATH = Path.home() / ".hermes" / "logs" / "skillclaw_feedback.log"

POSITIVE_THRESHOLD = 0.3
NEGATIVE_THRESHOLD = -0.3
DEFAULT_EFFECTIVENESS = 0.5
MAX_SESSIONS = 300

# Error indicators in tool results (specific, NOT generic words that appear in docs)
# REMOVED: "error", "failed" - appear in skill docs as text, cause massive false positives
_ERROR_KW = [
    "exception", "traceback", "crashed",
    "timeout", "killed", "out of memory",
    "syntaxerror", "indentationerror", "attributeerror",
    "typeerror:", "nameerror", "valueerror",
    "keyerror", "indexerror", "filenotfounderror",
    "zerodivisionerror", "modulenotfounderror",
]
# Success indicators in final assistant message
_SUCCESS_KW = ["完成", "成功", "✓", "complete", "done", "all passed", "passed", "没有问题"]
# Failure indicators (removed: "错误" appears in normal Chinese conversation;
# "error"/"failed" too generic - appear in docs and normal speech)
_FAILURE_KW = ["失败", "broken", "wrong", "crashed", "fatal"]


def log(msg: str):
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    line = "[%s] %s" % (stamp, msg)
    print(line)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    LOG_PATH.open("a").write(line + "\n")


def get_db():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def session_quality(messages):
    """Infer session quality score from messages. Returns float in [-1, 1]."""
    tool_errors = 0
    tool_calls = 0
    total_tool_results = 0

    last_assistant = ""

    for msg in messages:
        role = msg.get("role", "")
        content = str(msg.get("content", "") or "")

        if role == "assistant":
            last_assistant = content

        if role == "tool":
            total_tool_results += 1
            lower = content.lower()
            # Skip skill documentation content (self-contamination)
            if any(kw in lower for kw in [
                "sklll.md", "trigger_keywords", "_error_kw", "_debug_error",
                "known bug", "known pattern", "skill_authoring",
            ]):
                continue
            # Count distinct error types
            for kw in _ERROR_KW:
                if kw in lower:
                    tool_errors += 1
                    break

        if role == "assistant":
            tool_calls += len(msg.get("tool_calls", []))

    # Compute error rate
    if total_tool_results > 0:
        error_rate = tool_errors / total_tool_results
    else:
        error_rate = 0.0

    # Success/failure indicators from final message
    final_lower = last_assistant.lower()
    has_success = any(kw in final_lower for kw in _SUCCESS_KW)
    has_failure = any(kw in final_lower for kw in _FAILURE_KW)

    # Compute quality score
    if has_failure:
        base = -0.3
    elif has_success:
        base = 0.3
    else:
        base = 0.0

    # Penalize by error rate
    quality = base - (error_rate * 0.5)

    # Bonus for high tool call count (active session)
    if tool_calls > 10:
        quality += 0.1
    elif tool_calls > 5:
        quality += 0.05

    return max(-1.0, min(1.0, quality))


def extract_skills_from_session(messages):
    """Extract skill names used in this session."""
    skills = set()

    for msg in messages:
        if msg.get("role") != "assistant":
            continue

        # 1. Direct skill tool calls
        name = msg.get("name", "")
        if name and name.startswith("skill_"):
            skills.add(name)

        # 2. Tool calls
        for tc in msg.get("tool_calls", []):
            func = tc.get("function", {})
            fname = func.get("name", "") if isinstance(func, dict) else ""
            args = str(func.get("arguments", "")) if isinstance(func, dict) else ""

            if fname == "skill_view":
                # Extract skill name from arguments
                try:
                    args_dict = json.loads(args) if args.startswith("{") else {}
                    skill_name = args_dict.get("name", "")
                    if skill_name:
                        skills.add("skill_view:" + skill_name)
                except (json.JSONDecodeError, TypeError):
                    # Try regex extraction
                    m = re.search(r'name[=:\s]+["\']?([^"\'\s,\)]+)', args)
                    if m:
                        skills.add("skill_view:" + m.group(1).strip())

            elif fname == "skill_manage":
                try:
                    args_dict = json.loads(args) if args.startswith("{") else {}
                    skill_name = args_dict.get("name", "")
                    if skill_name:
                        skills.add("skill_manage:" + skill_name)
                except:
                    pass

            elif fname == "skills_list":
                skills.add("skills_list:list")

    # Normalize: remove prefix for display
    return {s for s in skills}


def process_sessions():
    """Process sessions and compute per-skill quality scores."""
    session_files = sorted(
        SESSION_DIR.glob("session_*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True
    )[:MAX_SESSIONS]

    skill_stats = {}
    sessions_processed = 0

    for f in session_files:
        try:
            data = json.loads(f.read_text())
            messages = data.get("messages", [])
            if not messages:
                continue

            quality = session_quality(messages)
            skills = extract_skills_from_session(messages)

            if not skills:
                continue

            sessions_processed += 1

            for skill in skills:
                if skill not in skill_stats:
                    skill_stats[skill] = {"positive": 0, "negative": 0, "neutral": 0, "total": 0}
                st = skill_stats[skill]
                st["total"] += 1
                if quality > POSITIVE_THRESHOLD:
                    st["positive"] += 1
                elif quality < NEGATIVE_THRESHOLD:
                    st["negative"] += 1
                else:
                    st["neutral"] += 1

        except (json.JSONDecodeError, OSError):
            pass

    # Compute effectiveness
    for name, st in skill_stats.items():
        if st["total"] > 0:
            st["effectiveness"] = st["positive"] / st["total"]
        else:
            st["effectiveness"] = DEFAULT_EFFECTIVENESS

    return skill_stats, sessions_processed


def upsert_feedback(skill_stats):
    """Write feedback to SkillClaw dashboard.db."""
    if not skill_stats:
        return 0

    conn = get_db()
    cur = conn.cursor()
    updated = 0
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    for full_name, st in skill_stats.items():
        # Normalize: extract skill name (remove prefix like "skill_view:")
        if ":" in full_name:
            skill_name = full_name.split(":", 1)[1]
        else:
            skill_name = full_name

        cur.execute(
            "SELECT positive_count, negative_count, neutral_count, effectiveness FROM skills WHERE name = ?",
            (skill_name,)
        )
        row = cur.fetchone()

        if row is None:
            continue

        cur_pos = row["positive_count"] or 0
        cur_neg = row["negative_count"] or 0
        cur_neu = row["neutral_count"] or 0
        cur_eff = row["effectiveness"] or DEFAULT_EFFECTIVENESS

        new_pos = cur_pos + st["positive"]
        new_neg = cur_neg + st["negative"]
        new_neu = cur_neu + st["neutral"]
        # Use weighted average: new sessions weighted with existing
        total_sessions = cur_pos + cur_neg + cur_neu + st["total"]
        if total_sessions > 0:
            new_eff = ((cur_eff * (cur_pos + cur_neg + cur_neu)) +
                       (st["effectiveness"] * st["total"])) / total_sessions
        else:
            new_eff = DEFAULT_EFFECTIVENESS

        cur.execute("""
            UPDATE skills SET
                positive_count = ?,
                negative_count = ?,
                neutral_count  = ?,
                effectiveness  = ?,
                updated_at     = ?
            WHERE name = ?
        """, (new_pos, new_neg, new_neu, new_eff, now, skill_name))

        if cur.rowcount > 0:
            updated += 1

    conn.commit()
    conn.close()
    return updated


def main():
    log("=== SkillClaw Auto-Feedback Starting ===")

    if not SESSION_DIR.exists():
        log("Session dir not found: %s" % SESSION_DIR)
        return

    if not DB_PATH.exists():
        log("Dashboard DB not found: %s" % DB_PATH)
        return

    skill_stats, sessions_processed = process_sessions()
    log("Processed %d sessions, found %d skills" % (sessions_processed, len(skill_stats)))

    if not skill_stats:
        log("No skill usage found in sessions.")
        return

    sorted_skills = sorted(
        skill_stats.items(),
        key=lambda x: x[1].get("effectiveness", 0),
        reverse=True
    )
    top5 = sorted_skills[:5]
    bottom3 = sorted_skills[-3:] if len(sorted_skills) > 5 else []

    top_str = ", ".join(
        "%s(%.2f,+%d/-%d)" % (n[:30], s.get("effectiveness", 0), s["positive"], s["negative"])
        for n, s in top5
    )
    log("Top skills: " + top_str)
    if bottom3:
        bot_str = ", ".join(
            "%s(%.2f,+%d/-%d)" % (n[:30], s.get("effectiveness", 0), s["positive"], s["negative"])
            for n, s in bottom3
        )
        log("Bottom skills: " + bot_str)

    updated = upsert_feedback(skill_stats)
    log("Updated %d skills in dashboard.db" % updated)

    # Final state
    conn = get_db()
    cur = conn.cursor()
    cur.execute("""
        SELECT name, effectiveness, positive_count, negative_count, neutral_count, session_count
        FROM skills
        WHERE positive_count > 0 OR negative_count > 0
        ORDER BY effectiveness DESC LIMIT 10
    """)
    rows = cur.fetchall()
    conn.close()

    if rows:
        log("Skills with derived feedback:")
        for row in rows:
            log("  %-40s eff=%.2f +%d -%d ~%d sessions=%d" % (
                row["name"][:40], row["effectiveness"],
                row["positive_count"], row["negative_count"],
                row["neutral_count"], row["session_count"]
            ))
    else:
        log("No skills updated (names may not match dashboard DB).")

    log("=== Auto-Feedback Complete ===\n")


if __name__ == "__main__":
    main()
