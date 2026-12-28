#!/system/bin/sh
# Cleanly stop the NX-AI router and any running llama-server worker.

SCRIPT_DIR=$(cd "$(dirname "$0")" 2>/dev/null && pwd)
AI_DIR="${NX_AI_DIR:-/sdcard/Download/ai}"
if [ ! -f "$AI_DIR/ai-router.py" ] && [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/ai-router.py" ]; then
  AI_DIR="$SCRIPT_DIR"
fi
if [ -f "$AI_DIR/nx-ai.env" ]; then
  . "$AI_DIR/nx-ai.env"
fi
AI_DIR="${NX_AI_DIR:-$AI_DIR}"
NX_MODE="${NX_MODE:-auto}"

if [ "$(id -u)" -ne 0 ] && [ "$NX_MODE" != "non-root" ] && command -v su >/dev/null 2>&1; then
  if su -c "id -u" 2>/dev/null | grep -q '^0$'; then
    exec su -c "sh '$AI_DIR/stop-ai.sh'"
  fi
fi

for PID_FILE in /data/local/tmp/llama/ai-router.pid "$AI_DIR/ai-router.pid"; do
  if [ -f "$PID_FILE" ]; then
    PID=$(cat "$PID_FILE" 2>/dev/null)
    if [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null; then
      kill "$PID" 2>/dev/null || true
    fi
    rm -f "$PID_FILE"
  fi
done

pkill -TERM -f "ai-router.py" 2>/dev/null || true
pkill -TERM -f "llama-server" 2>/dev/null || true
sleep 2
pkill -KILL -f "ai-router.py" 2>/dev/null || true
pkill -KILL -f "llama-server" 2>/dev/null || true
echo "NX-AI stopped and memory freed."
