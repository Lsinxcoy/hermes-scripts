#!/bin/bash
# Hermes Gateway Startup Script
# Called by WSL .bashrc or manually

LOG_FILE="$HOME/.hermes/logs/autostart.log"

log_msg() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $1" >> "$LOG_FILE"
}

# Check if gateway is already running
if systemctl is-active --quiet hermes-gateway 2>/dev/null; then
    log_msg "Gateway already running"
    exit 0
fi

# Try to start via systemd
if command -v systemctl &>/dev/null && [[ ! -w /run/nologin ]]; then
    log_msg "Starting gateway via systemd..."
    sudo systemctl start hermes-gateway 2>&1 | tee -a "$LOG_FILE"
    
    sleep 2
    
    if systemctl is-active --quiet hermes-gateway; then
        log_msg "Gateway started successfully"
    else
        log_msg "Systemd start failed, trying direct start..."
        nohup hermes gateway run > /dev/null 2>&1 &
        sleep 3
        log_msg "Direct start attempted"
    fi
else
    log_msg "Systemd not available, using direct start..."
    # Direct start for non-systemd environments
    nohup hermes gateway run > /dev/null 2>&1 &
    sleep 3
    log_msg "Direct start attempted"
fi

# Verify
sleep 2
if pgrep -f "gateway run" > /dev/null; then
    log_msg "Gateway is running"
else
    log_msg "Warning: Gateway may not be running"
fi
