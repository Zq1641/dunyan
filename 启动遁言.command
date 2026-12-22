#!/bin/bash
cd "$(dirname "$0")"
# 自动关闭旧的遁言后台进程，确保每次双击都加载最新后端代码
pkill -f "run_dunyan.py" 2>/dev/null || true
sleep 0.3
python3 run_dunyan.py
