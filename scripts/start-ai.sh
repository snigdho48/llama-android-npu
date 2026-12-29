#!/system/bin/sh
# Start the NX-AI router (oMLX-style local AI router + Next.js UI).
# Works rooted (re-executes itself through su) and non-root (runs as the Termux user).
# Settings written by install.sh live in nx-ai.env next to this script.

SCRIPT_DIR=$(cd "$(dirname "$0")" 2>/dev/null && pwd)
AI_DIR="${NX_AI_DIR:-/sdcard/Download/ai}"
if [ ! -f "$AI_DIR/ai-router.py" ] && [ -n "$SCRIPT_DIR" ] && [ -f "$SCRIPT_DIR/ai-router.py" ]; then
  AI_DIR="$SCRIPT_DIR"
fi

# Load installer settings (NX_PORT, NX_LISTEN_HOST, NX_MODE, binary paths, ...)
if [ -f "$AI_DIR/nx-ai.env" ]; then
  . "$AI_DIR/nx-ai.env"
fi
AI_DIR="${NX_AI_DIR:-$AI_DIR}"
NX_MODE="${NX_MODE:-auto}"
NX_PORT="${NX_PORT:-8100}"
export NX_AI_DIR="$AI_DIR" NX_PORT NX_MODE
[ -n "$NX_LISTEN_HOST" ] && export NX_LISTEN_HOST
[ -n "$NX_LLAMA_HOME" ] && export NX_LLAMA_HOME
[ -n "$NX_UI_DIR" ] && export NX_UI_DIR
[ -n "$NX_SD_BIN" ] && export NX_SD_BIN
[ -n "$NX_SD_NPU_BIN" ] && export NX_SD_NPU_BIN
[ -n "$NX_SD_NPU_DIR" ] && export NX_SD_NPU_DIR
[ -n "$NX_RAM_RESERVE_MB" ] && export NX_RAM_RESERVE_MB
[ -n "$NX_MAX_CONCURRENT_DOWNLOADS" ] && export NX_MAX_CONCURRENT_DOWNLOADS

# Rooted installs elevate so llama-server can use the Hexagon NPU, cgroups and UFS swap.
if [ "$(id -u)" -ne 0 ] && [ "$NX_MODE" != "non-root" ] && command -v su >/dev/null 2>&1; then
  if su -c "id -u" 2>/dev/null | grep -q '^0$'; then
    exec su -c "sh '$AI_DIR/start-ai.sh'"
  elif [ "$NX_MODE" = "root" ]; then
    echo "ERROR: --mode root was selected but su did not grant root."
    exit 1
  fi
fi
IS_ROOT=0
[ "$(id -u)" -eq 0 ] && IS_ROOT=1

PID_FILE="/data/local/tmp/llama/ai-router.pid"
if [ "$IS_ROOT" -eq 0 ]; then
  PID_FILE="$AI_DIR/ai-router.pid"
fi
LOG_FILE="$AI_DIR/logs/ai-router.log"

PYTHON_BIN="/data/data/com.termux/files/usr/bin/python3"
[ -x "$PYTHON_BIN" ] || PYTHON_BIN=$(command -v python3 2>/dev/null || command -v python 2>/dev/null)
if [ -z "$PYTHON_BIN" ]; then
  echo "ERROR: python3 not found. Install it in Termux with: pkg install python"
  exit 1
fi
CURL_BIN="/data/data/com.termux/files/usr/bin/curl"
[ -x "$CURL_BIN" ] || CURL_BIN=$(command -v curl 2>/dev/null)

if [ -d /data/data/com.termux/files/usr/lib ]; then
  export LD_LIBRARY_PATH="/data/data/com.termux/files/usr/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi

# Auto-activate the UFS swapfile if present and not mounted (root only)
if [ "$IS_ROOT" -eq 1 ]; then
  SWAPFILE="${NX_UFS_SWAP_PATH:-/data/local/swapfile}"
  if [ -f "$SWAPFILE" ] && ! grep -q "$SWAPFILE" /proc/swaps 2>/dev/null; then
    swapon -p "${NX_UFS_SWAP_PRIORITY:-32767}" "$SWAPFILE" 2>/dev/null || swapon "$SWAPFILE" 2>/dev/null || true
  fi
  # If the swapfile is active below zram's priority and holds little data (< 512 MB), raise it
  # above zram so storage swap fills first and swapped pages leave RAM.
  SWAPPRIO="${NX_UFS_SWAP_PRIORITY:-32767}"
  if [ -f "$SWAPFILE" ] && [ "$SWAPPRIO" -gt 0 ] 2>/dev/null; then
    CUR=$(awk -v p="$SWAPFILE" '$1==p {print $5}' /proc/swaps 2>/dev/null)
    USED=$(awk -v p="$SWAPFILE" '$1==p {print int($4/1024)}' /proc/swaps 2>/dev/null)
    ZMAX=$(awk 'NR>1 && $1 ~ /zram/ {if ($5>m) m=$5} END {print m+0}' /proc/swaps 2>/dev/null)
    if [ -n "$CUR" ] && [ "$CUR" -le "$ZMAX" ] && [ -n "$USED" ] && [ "$USED" -lt 512 ]; then
      swapoff "$SWAPFILE" 2>/dev/null && { swapon -p "$SWAPPRIO" "$SWAPFILE" 2>/dev/null || swapon -p "$CUR" "$SWAPFILE" 2>/dev/null || true; }
    fi
  fi
  mkdir -p /data/local/tmp/llama/tmp 2>/dev/null || true
fi

mkdir -p "$AI_DIR/models" "$AI_DIR/cache" "$AI_DIR/logs" "$AI_DIR/image-models" "$AI_DIR/video-models"

if [ -f "$PID_FILE" ]; then
  OLD_PID=$(cat "$PID_FILE" 2>/dev/null)
  if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
    LAN_IP=$(ip -4 addr show wlan0 2>/dev/null | awk '/inet /{print $2}' | cut -d/ -f1 | head -n 1)
    echo "NX-AI router is already running (PID $OLD_PID)."
    echo "Phone UI: http://127.0.0.1:$NX_PORT/admin/"
    [ -n "$LAN_IP" ] && echo "LAN UI:   http://$LAN_IP:$NX_PORT/admin/"
    exit 0
  fi
  rm -f "$PID_FILE"
fi

cd "$AI_DIR" || exit 1
nohup "$PYTHON_BIN" -u "$AI_DIR/ai-router.py" > "$LOG_FILE" 2>&1 < /dev/null &
NEW_PID=$!
echo "$NEW_PID" > "$PID_FILE"

i=0
READY=0
while [ $i -lt 15 ]; do
  if ! kill -0 "$NEW_PID" 2>/dev/null; then
    echo "ERROR: ai-router exited unexpectedly:"
    tail -n 20 "$LOG_FILE"
    rm -f "$PID_FILE"
    exit 1
  fi
  if [ -n "$CURL_BIN" ]; then
    CODE=$("$CURL_BIN" -s -o /dev/null -w "%{http_code}" "http://127.0.0.1:$NX_PORT/v1/models" 2>/dev/null || echo 000)
  else
    CODE=000
    sleep 2
  fi
  if [ "$CODE" = "200" ]; then
    READY=1
    break
  fi
  sleep 1
  i=$((i+1))
done

LAN_IP=$(ip -4 addr show wlan0 2>/dev/null | awk '/inet /{print $2}' | cut -d/ -f1 | head -n 1)
if [ "$READY" -eq 1 ] || [ -z "$CURL_BIN" ]; then
  echo "NX-AI started (PID $NEW_PID) on port $NX_PORT - models load on demand."
  echo "Phone UI: http://127.0.0.1:$NX_PORT/admin/"
  [ -n "$LAN_IP" ] && echo "LAN UI:   http://$LAN_IP:$NX_PORT/admin/"
  echo "Models:   $AI_DIR/models"
  echo "Logs:     $LOG_FILE"
else
  echo "NX-AI started (PID $NEW_PID), still initializing. Check $LOG_FILE"
fi
