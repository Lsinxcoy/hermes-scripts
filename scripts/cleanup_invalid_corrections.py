#!/usr/bin/env python3
"""
自动清理 Self-Improving 中的无效纠正
- AI 内部独白
- Review Agent 误判
- 空内容
"""

from pathlib import Path
import re

CORRECTIONS_FILE = Path.home() / ".hermes/self-improving/corrections.md"

# AI 独白模式
AI_MONOLOGUE_PATTERNS = [
    "现在我理解问题了",
    "让我帮你算一笔账",
    "## 验证报告结果",
    "## 修复完成",
    "## BUG 修复总结",
    "## 本能触发集成完成",
    "## 本能集成完成",
    "## Evolution Systems Status",
    "## SkillClaw 完整工作流",
    "## 本次修复的 BUG",
    "验证脚本现在显示正确了",
    "Review Agent 在错误地捕获",
    "数据正确了，但验证脚本",
    "问题：Review Agent 在持续",
    "## PRM 启用完成",
    "**更新完成**",
    "## 技能更新摘要",
    "## 三个进化系统状态总结",
    "让我分析本次会话中",
    "正在验证三个进化系统",
    "(detected via review)",
]

# Review Agent 检测到的无效内容模式
INVALID_CONTENT_PREFIXES = [
    "## ",
    "**更新完成**",
    "让我帮你算",
    "让我分析",
    "正在验证",
]

def cleanup():
    """清理无效纠正"""
    if not CORRECTIONS_FILE.exists():
        print("✗ corrections.md not found")
        return
    
    content = open(CORRECTIONS_FILE).read()
    lines = content.split('\n')
    
    deprecated_count = 0
    clean_lines = []
    
    for line in lines:
        should_deprecate = False
        
        # 检查是否是纠正条目行
        if line.startswith('| 2026-'):
            # 检查 AI 独白模式
            for pattern in AI_MONOLOGUE_PATTERNS:
                if pattern in line:
                    should_deprecate = True
                    break
            
            # 检查无效内容前缀
            if not should_deprecate:
                for prefix in INVALID_CONTENT_PREFIXES:
                    if prefix in line:
                        should_deprecate = True
                        break
        
        if should_deprecate:
            # 标记为 Deprecated
            parts = line.split('|')
            if len(parts) > 8:
                parts[8] = ' Deprecated '
                line = '|'.join(parts)
            deprecated_count += 1
        
        clean_lines.append(line)
    
    # 保存
    open(CORRECTIONS_FILE, 'w').write('\n'.join(clean_lines))
    
    # 统计
    active = [l for l in clean_lines if l.startswith('| 2026-') and 'Deprecated' not in l]
    
    print(f"✓ Cleaned {deprecated_count} invalid corrections")
    print(f"  Active: {len(active)}")
    
    return deprecated_count

if __name__ == "__main__":
    cleanup()
