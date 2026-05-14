# Hermes Scripts & Utilities

Hermes Agent 的自动化脚本集合，包含三系统进化循环（MSTAR + SkillClaw + Homunculus）、SkillClaw 自动反馈 + PRM 路由、MCP Skill 验证守护进程、Swarm Orchestrator 自维护 DAG、达尔文 skill 自动优化桥等。

## 脚本说明

| 脚本 | 用途 | 调度 |
|------|------|------|
| `mstar_evolution_cron.py` | hermes_mstar 进化周期 | 每天 09:00 |
| `skillclaw_auto_feedback.py` | 从 session 自动推导 skill 质量 | 每6小时 |
| `self_improving_to_homunculus.py` | corrections → 本能生成 | 每天 10:00 |
| `skill闭环_darwin_bridge.py` | SkillClaw低分 → darwin优化 | 每6小时 |
| `mcp_skill_verifier.py` | skill 可用性检查 | 每30分钟 |
| `swarm_activator.py` | 自维护 DAG | 每天 10:30 |
| `verify_evolution_value.py` | 三系统验证报告 | 每周一 09:00 |
| `wal_checkpoint.sh` | WAL checkpoint | 每6小时 |
| `hermes-start.sh` | WSL 启动脚本 | 手动 |

## Agent 模块

| 模块 | 用途 |
|------|------|
| `agent/skill_prm_router.py` | PRM 预测驱动 skill 路由 |

## 集成状态

- **验证**: 100% (Self-Improving 83%, Homunculus 100%, SkillClaw 100%)
- **Crons**: 10 个任务通过 Hermes cron 调度器运行
- **GitHub**: Lsinxcoy/hermes-scripts

## 新增闭环

```
SkillClaw DB (低分skill)
    ↓ skill闭环_darwin_bridge.py
darwin-skill 自动优化
    ↓ 效果回写
SkillClaw DB (重新评分)
    ↓ PRM预测
skill_prm_router.py (任务路由优化)
    ↓
Self-Improving (纠正)
    ↓ self_improving_to_homunculus.py
Homunculus (本能生成)
    ↓ 本能触发
MSTAR FitnessTracker (program fitness boost)
    ↓
EvolutionEngine (变异优化)
```
