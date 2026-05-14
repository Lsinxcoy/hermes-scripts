#!/bin/bash
# 更新 hermes crontab（添加新集成的 cron jobs）
SCRIPT=$(cat << 'SCRIPT'
0 9 * * * cd ~/.hermes && /home/lsiny/.hermes/hermes-agent/venv/bin/python3 scripts/self_improving.py heartbeat >> ~/.hermes/logs/heartbeat.log 2>&1
0 */6 * * * /home/lsiny/.hermes/scripts/wal_checkpoint.sh >> /home/lsiny/.hermes/logs/wal_checkpoint.log 2>&1
# 每周一 09:00 运行进化系统验证
0 9 * * 1 cd /home/lsiny && python3 ~/.hermes/scripts/verify_evolution_value.py --weekly >> ~/.hermes/logs/evolution_weekly.log 2>&1
# 每小时清理卡住的 MCP minimax 进程
0 * * * * pkill -f 'minimax-coding-plan-mcp' 2>/dev/null
# MSTAR Daily Evolution - 每天 9:00 (hermes_mstar v2.0)
0 9 * * * /home/lsiny/.hermes/hermes-agent/venv/bin/python3 ~/.hermes/scripts/mstar_evolution_cron.py >> ~/.hermes/logs/mstar_evolution.log 2>&1
# SkillClaw Auto-Feedback - 每6小时
0 */6 * * * /home/lsiny/.hermes/hermes-agent/venv/bin/python3 /home/lsiny/.hermes/scripts/skillclaw_auto_feedback.py >> /home/lsiny/.hermes/logs/skillclaw_feedback.log 2>&1
# Self-Improving → Homunculus 本能生成 - 每天 10:00
0 10 * * * /home/lsiny/.hermes/hermes-agent/venv/bin/python3 ~/.hermes/scripts/self_improving_to_homunculus.py >> ~/.hermes/logs/instinct_generator.log 2>&1
# SkillClaw → darwin 自动优化桥 - 每6小时
30 */6 * * * /home/lsiny/.hermes/hermes-agent/venv/bin/python3 ~/.hermes/scripts/skill闭环_darwin_bridge.py >> ~/.hermes/logs/darwin_bridge.log 2>&1
# MCP Skill Verifier - 每30分钟
*/30 * * * * /home/lsiny/.hermes/hermes-agent/venv/bin/python3 ~/.hermes/scripts/mcp_skill_verifier.py >> ~/.hermes/logs/skill_verifier.log 2>&1
# Swarm Orchestrator 自维护 DAG - 每天 10:30
30 10 * * * /home/lsiny/.hermes/hermes-agent/venv/bin/python3 ~/.hermes/scripts/swarm_activator.py >> ~/.hermes/logs/swarm_hermes.log 2>&1
SCRIPT
)
echo "$SCRIPT" | crontab -
