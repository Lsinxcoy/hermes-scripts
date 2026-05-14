#!/bin/bash
# WAL Checkpoint Script - 定期将WAL合并回主数据库
# 用法: ./wal_checkpoint.sh 或加入crontab

DB_PATH="/home/lsiny/.hermes/state.db"
LOG_FILE="/home/lsiny/.hermes/logs/wal_checkpoint.log"

# 使用sqlite3执行TRUNCATE checkpoint（完全同步）
sqlite3 "$DB_PATH" "PRAGMA wal_checkpoint(TRUNCATE);" 2>/dev/null

# 记录结果
WAL_SIZE=$(stat -c%s "${DB_PATH}-wal" 2>/dev/null || echo 0)
DB_SIZE=$(stat -c%s "$DB_PATH" 2>/dev/null || echo 0)
echo "$(date '+%Y-%m-%d %H:%M:%S') - DB: $((DB_SIZE/1024/1024))MB, WAL: $((WAL_SIZE/1024))KB checkpointed" >> "$LOG_FILE"

echo "Checkpoint complete. WAL size: $((WAL_SIZE/1024))KB"
