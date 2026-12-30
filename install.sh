#!/usr/bin/env bash
# NX-AI one-script installer.
#
# Run it ON the phone inside Termux:
#   git clone https://github.com/snigdho48/llama-android-npu.git
#   cd llama-android-npu && bash install.sh
#
# Or run it on a computer with adb connected to the phone (files are pushed with adb):
#   bash install.sh --serial <adb-serial>
#
# Run "bash install.sh --help" for every option.

set -euo pipefail

REPO_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

# ---------------------------------------------------------------- defaults
INSTALL_DIR="/sdcard/Download/ai"
PORT="8100"
HOST="0.0.0.0"
MODE="auto"
UFS_SWAP_GB=""            # empty = leave swap untouched
UFS_SWAP_PATH="/data/local/swapfile"
UFS_SWAP_PRIORITY="match-zram"   # balanced: spread swapped pages across UFS and zram
ZRAM_GB=""
ZRAM_ALGO=""
RAM_RESERVE_MB="1024"
NPU_CACHE_TYPE_K="f16"
MAX_CONCURRENT="2"
LLAMA_DIR="/data/local/tmp/llama/llama-b13574"
SD_DIR="/data/local/tmp/sd"
SD_NPU_DIR="/data/local/tmp/sd-npu"
AUTOSTART=0
BUILD_UI="auto"           # auto | yes | no
ASSUME_YES=0
SERIAL=""
FORCE_TARGET=""           # device | adb
RESTART=0
DRY_RUN=0

usage() {
  cat <<'USAGE'
NX-AI installer

Usage:
  bash install.sh [options]

Target & location:
  --dir <path>                    Install directory (default: /sdcard/Download/ai)
  --port <port>                   HTTP port for the UI and OpenAI API (default: 8100)
  --host <host>                   Listen address (default: 0.0.0.0)
  --mode auto|root|non-root       Privilege mode (default: auto = root when su works)
  --root / --no-root              Shortcuts for --mode root / --mode non-root
  --serial <adb-serial>           adb device serial (only when running from a computer)
  --adb                           Force adb mode (running from a computer)

Memory (root only):
  --ufs-swap <GB>                 Create/resize the UFS swapfile (e.g. 16, 8; 0 = skip)
  --ufs-swap-path <path>          Swapfile path (default: /data/local/swapfile; never a raw LUN)
  --ufs-swap-priority <mode|int>  Swap policy (default: match-zram)
                                  match-zram, balanced: same priority as zram; use both
                                  ufs-first: UFS before zram; more RAM headroom, slower
                                  zram-first: zram before UFS; faster, uses RAM
                                  <int>: fixed swapon priority (-32768 to 32767)
  --zram <GB>                     Resize zram (e.g. 12)
  --zram-algo <lz4|zstd|lzo-rle>  zram compression algorithm

Runtime tuning:
  --ram-reserve-mb <MB>           Main RAM (MemAvailable) kept free by the RAM guard (default: 1024)
  --min-free-mb <MB>              Alias for --ram-reserve-mb
  --npu-cache-type-k <type>       K cache type for Hexagon NPU models: f16 (default), q8_0 or q4_0
  --max-concurrent-downloads <n>  Simultaneous downloads, 0 = unlimited (default: 2)
  --llama-dir <path>              llama.cpp directory containing bin/llama-server
  --sd-dir <path>                 stable-diffusion.cpp directory containing sd-cli (Vulkan/CPU)
  --sd-npu-dir <path>             Hexagon NPU sd-cli directory

Boot & UI:
  --autostart                     Install /data/adb/service.d boot scripts (root only)
  --build-ui                      Build the Next.js UI (fails if Node.js is missing)
  --skip-ui-build                 Do not build the UI
  --restart                       Restart the router if it is already running

Other:
  --yes, -y                       Non-interactive; answer yes to confirmations
  --dry-run                       Print what would be done without changing anything
  --help, -h                      Show this help

Examples:
  # Rooted phone, 16 GB UFS swap + 12 GB zram, start on boot
  bash install.sh --mode root --ufs-swap 16 --zram 12 --autostart --yes

  # Non-root Termux install
  bash install.sh --mode non-root --dir /sdcard/Download/ai --yes

  # From a computer over adb
  bash install.sh --serial <adb-serial> --mode root --ufs-swap 16 --yes
USAGE
}

die() { echo "ERROR: $*" >&2; exit 1; }
info() { echo "==> $*"; }
warn() { echo "WARNING: $*" >&2; }

need_value() { [ $# -ge 2 ] && [ -n "${2:-}" ] || die "$1 needs a value"; }
is_uint() { [[ "$1" =~ ^[0-9]+$ ]]; }
is_int() { [[ "$1" =~ ^-?[0-9]+$ ]]; }

while [ $# -gt 0 ]; do
  case "$1" in
    --dir) need_value "$@"; INSTALL_DIR="$2"; shift 2 ;;
    --port) need_value "$@"; PORT="$2"; shift 2 ;;
    --host) need_value "$@"; HOST="$2"; shift 2 ;;
    --mode) need_value "$@"; MODE="$2"; shift 2 ;;
    --root) MODE="root"; shift ;;
    --no-root) MODE="non-root"; shift ;;
    --ufs-swap) need_value "$@"; UFS_SWAP_GB="$2"; shift 2 ;;
    --ufs-swap-path) need_value "$@"; UFS_SWAP_PATH="$2"; shift 2 ;;
    --ufs-swap-priority) need_value "$@"; UFS_SWAP_PRIORITY="$2"; shift 2 ;;
    --zram) need_value "$@"; ZRAM_GB="$2"; shift 2 ;;
    --zram-algo) need_value "$@"; ZRAM_ALGO="$2"; shift 2 ;;
    --ram-reserve-mb|--min-free-mb) need_value "$@"; RAM_RESERVE_MB="$2"; shift 2 ;;
    --npu-cache-type-k) need_value "$@"; NPU_CACHE_TYPE_K=$(printf "%s" "$2" | tr "A-Z" "a-z"); shift 2 ;;
    --max-concurrent-downloads) need_value "$@"; MAX_CONCURRENT="$2"; shift 2 ;;
    --llama-dir) need_value "$@"; LLAMA_DIR="$2"; shift 2 ;;
    --sd-dir) need_value "$@"; SD_DIR="$2"; shift 2 ;;
    --sd-npu-dir) need_value "$@"; SD_NPU_DIR="$2"; shift 2 ;;
    --autostart) AUTOSTART=1; shift ;;
    --build-ui) BUILD_UI="yes"; shift ;;
    --skip-ui-build) BUILD_UI="no"; shift ;;
    --restart) RESTART=1; shift ;;
    --serial) need_value "$@"; SERIAL="$2"; shift 2 ;;
    --adb) FORCE_TARGET="adb"; shift ;;
    --device) FORCE_TARGET="device"; shift ;;
    --yes|-y) ASSUME_YES=1; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --help|-h) usage; exit 0 ;;
    *) die "Unknown option: $1 (see --help)" ;;
  esac
done

# ---------------------------------------------------------------- validation
[[ "$INSTALL_DIR" =~ ^/[A-Za-z0-9._/-]+$ ]] || die "--dir must be an absolute path without spaces: $INSTALL_DIR"
INSTALL_DIR="${INSTALL_DIR%/}"
[ -n "$INSTALL_DIR" ] || die "--dir must not be /"
is_uint "$PORT" && [ "$PORT" -ge 1 ] && [ "$PORT" -le 65535 ] || die "--port must be 1-65535"
[[ "$HOST" =~ ^[A-Za-z0-9.:-]+$ ]] || die "--host contains invalid characters"
case "$MODE" in auto|root|non-root) ;; *) die "--mode must be auto, root or non-root" ;; esac
if [ -n "$UFS_SWAP_GB" ]; then
  is_uint "$UFS_SWAP_GB" && [ "$UFS_SWAP_GB" -le 128 ] || die "--ufs-swap must be a whole number of GB (0-128)"
fi
[[ "$UFS_SWAP_PATH" =~ ^/[A-Za-z0-9._/-]+$ ]] || die "--ufs-swap-path must be an absolute path"
case "$UFS_SWAP_PATH" in
  /dev/*) die "--ufs-swap-path must be a file, not a block device (never use a raw UFS LUN such as LUN 5)" ;;
esac
SWAP_BASE=$(basename "$UFS_SWAP_PATH" | tr 'A-Z' 'a-z')
case "$SWAP_BASE" in
  *lun*) die "--ufs-swap-path must not point at a LUN" ;;
esac
if [ "$UFS_SWAP_PRIORITY" = balanced ]; then UFS_SWAP_PRIORITY=match-zram; fi
case "$UFS_SWAP_PRIORITY" in
  match-zram|ufs-first|zram-first) ;;
  *)
    is_int "$UFS_SWAP_PRIORITY" && [ "$UFS_SWAP_PRIORITY" -ge -32768 ] 2>/dev/null && [ "$UFS_SWAP_PRIORITY" -le 32767 ] 2>/dev/null \
      || die "--ufs-swap-priority must be match-zram (balanced), ufs-first, zram-first, or an integer between -32768 and 32767"
    ;;
esac
if [ -n "$ZRAM_GB" ]; then
  is_uint "$ZRAM_GB" && [ "$ZRAM_GB" -ge 1 ] && [ "$ZRAM_GB" -le 64 ] || die "--zram must be a whole number of GB (1-64)"
fi
if [ -n "$ZRAM_ALGO" ]; then
  case "$ZRAM_ALGO" in lz4|zstd|lzo-rle) ;; *) die "--zram-algo must be lz4, zstd or lzo-rle" ;; esac
  [ -n "$ZRAM_GB" ] || warn "--zram-algo given without --zram; the algorithm is applied only when zram is resized"
fi
is_uint "$RAM_RESERVE_MB" && [ "$RAM_RESERVE_MB" -ge 256 ] || die "--ram-reserve-mb must be a whole number of MB (at least 256)"
case "$NPU_CACHE_TYPE_K" in f16|q8_0|q4_0) ;; *) die "--npu-cache-type-k must be f16, q8_0 or q4_0" ;; esac
is_uint "$MAX_CONCURRENT" || die "--max-concurrent-downloads must be a whole number (0 = unlimited)"
for p in "$LLAMA_DIR" "$SD_DIR" "$SD_NPU_DIR"; do
  [[ "$p" =~ ^/[A-Za-z0-9._/-]+$ ]] || die "binary directories must be absolute paths without spaces: $p"
done

ROOT_ONLY_REQUESTED=0
if [ -n "$UFS_SWAP_GB" ] && [ "$UFS_SWAP_GB" != "0" ]; then ROOT_ONLY_REQUESTED=1; fi
[ -n "$ZRAM_GB" ] && ROOT_ONLY_REQUESTED=1
[ -n "$ZRAM_ALGO" ] && ROOT_ONLY_REQUESTED=1
[ "$AUTOSTART" -eq 1 ] && ROOT_ONLY_REQUESTED=1
if [ "$MODE" = "non-root" ] && [ "$ROOT_ONLY_REQUESTED" -eq 1 ]; then
  die "--ufs-swap, --zram, --zram-algo and --autostart need root; remove them or use --mode root"
fi

confirm() {
  local prompt="$1"
  if [ "$ASSUME_YES" -eq 1 ]; then return 0; fi
  if [ ! -t 0 ]; then die "$prompt (re-run with --yes to confirm non-interactively)"; fi
  local ans=""
  read -r -p "$prompt [y/N] " ans || true
  [[ "$ans" =~ ^[Yy] ]]
}

# ---------------------------------------------------------------- where are we running?
ON_DEVICE=0
if [ "$FORCE_TARGET" = "device" ]; then ON_DEVICE=1
elif [ "$FORCE_TARGET" = "adb" ] || [ -n "$SERIAL" ]; then ON_DEVICE=0
elif [ -d /data/data/com.termux/files/usr ] || [ "$(uname -o 2>/dev/null || true)" = "Android" ]; then ON_DEVICE=1
fi

ADB=(adb)
[ -n "$SERIAL" ] && ADB=(adb -s "$SERIAL")

if [ "$ON_DEVICE" -eq 0 ]; then
  command -v adb >/dev/null 2>&1 || die "Not running on Android and adb was not found. Run this inside Termux, or install adb."
  DEV_COUNT=$("${ADB[@]}" devices | awk 'NR>1 && $2=="device"' | wc -l | tr -d ' ')
  if [ -z "$SERIAL" ] && [ "$DEV_COUNT" != "1" ]; then
    die "Expected exactly one adb device, found $DEV_COUNT. Pass --serial <adb-serial>."
  fi
  "${ADB[@]}" get-state >/dev/null 2>&1 || die "adb device is not ready"
fi

# Run a shell command on the phone (locally or through adb).
dev_sh() {
  if [ "$ON_DEVICE" -eq 1 ]; then sh -c "$1"; else "${ADB[@]}" shell "$1"; fi
}
# Run a shell command on the phone as root.
root_sh() {
  if [ "$ON_DEVICE" -eq 1 ]; then
    if [ "$(id -u)" -eq 0 ]; then sh -c "$1"; else su -c "$1"; fi
  else
    "${ADB[@]}" shell "su -c $(printf '%q' "$1")"
  fi
}
have_root() {
  if [ "$ON_DEVICE" -eq 1 ] && [ "$(id -u)" -eq 0 ]; then return 0; fi
  local out
  out=$(root_sh "id -u" 2>/dev/null | tr -d '\r' || true)
  [ "$out" = "0" ]
}

IS_ROOT=0
if [ "$MODE" != "non-root" ] && have_root; then IS_ROOT=1; fi
if [ "$MODE" = "root" ] && [ "$IS_ROOT" -ne 1 ]; then
  die "--mode root requested, but root (su) is not available"
fi
if [ "$IS_ROOT" -ne 1 ] && [ "$ROOT_ONLY_REQUESTED" -eq 1 ]; then
  die "Root-only options were requested (--ufs-swap/--zram/--autostart) but root is not available"
fi
EFFECTIVE_MODE="non-root"
[ "$IS_ROOT" -eq 1 ] && EFFECTIVE_MODE="root"
if [ "$ON_DEVICE" -eq 1 ]; then info "Target: this Android device, mode: $EFFECTIVE_MODE"
else info "Target: adb device, mode: $EFFECTIVE_MODE"; fi

# ---------------------------------------------------------------- dependencies
if [ "$ON_DEVICE" -eq 1 ]; then
  if ! command -v python3 >/dev/null 2>&1 && [ ! -x /data/data/com.termux/files/usr/bin/python3 ]; then
    if command -v pkg >/dev/null 2>&1 && confirm "python3 is missing. Install it with 'pkg install python'?"; then
      pkg install -y python
    else
      die "python3 not found. In Termux run: pkg install python"
    fi
  fi
  PY=$(command -v python3 || echo /data/data/com.termux/files/usr/bin/python3)
  "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' || die "Python 3.8+ is required"
  info "Python: $("$PY" --version 2>&1)"
  command -v curl >/dev/null 2>&1 || warn "curl not found (pkg install curl). Downloads and readiness checks use it."
else
  if ! dev_sh "test -x /data/data/com.termux/files/usr/bin/python3" >/dev/null 2>&1; then
    warn "Termux python3 not found at /data/data/com.termux/files/usr/bin/python3. Install Termux and run: pkg install python curl"
  fi
fi

# ---------------------------------------------------------------- UI build
UI_OUT="$REPO_DIR/ui/out"
if [ "$BUILD_UI" != "no" ] && [ ! -f "$UI_OUT/admin/index.html" ]; then
  if command -v npm >/dev/null 2>&1; then
    if [ "$DRY_RUN" -eq 1 ]; then
      info "[dry-run] would build UI in $REPO_DIR/ui"
    else
      info "Building Next.js UI"
      (cd "$REPO_DIR/ui" && npm ci --no-audit --no-fund && npm run build)
    fi
  elif [ "$BUILD_UI" = "yes" ]; then
    die "--build-ui requested but npm (Node.js) is not installed"
  else
    warn "Node.js/npm not found and no prebuilt ui/out. Build on a computer: cd ui && npm ci && npm run build"
  fi
elif [ "$BUILD_UI" = "yes" ]; then
  command -v npm >/dev/null 2>&1 || die "--build-ui requested but npm (Node.js) is not installed"
  if [ "$DRY_RUN" -eq 0 ]; then
    info "Rebuilding Next.js UI"
    (cd "$REPO_DIR/ui" && npm ci --no-audit --no-fund && npm run build)
  fi
fi

# ---------------------------------------------------------------- copy files
STAGE="/data/local/tmp/nx-ai-install"
RUNNING=0
if dev_sh "pgrep -f ai-router.py >/dev/null 2>&1"; then RUNNING=1; fi
if [ "$RUNNING" -eq 1 ] && [ "$RESTART" -eq 0 ]; then
  warn "The NX-AI router is running. Files will be updated, but the running process keeps the old code until you restart it (or pass --restart)."
fi

if [ "$DRY_RUN" -eq 1 ]; then
  info "[dry-run] would install router, modules, scripts and UI into $INSTALL_DIR"
else
  info "Installing into $INSTALL_DIR"
  dev_sh "mkdir -p '$INSTALL_DIR/models' '$INSTALL_DIR/image-models' '$INSTALL_DIR/video-models' '$INSTALL_DIR/logs' '$INSTALL_DIR/cache' '$INSTALL_DIR/ui'"

  if [ "$ON_DEVICE" -eq 1 ]; then
    cp "$REPO_DIR"/router/*.py "$INSTALL_DIR/"
    [ -f "$REPO_DIR/router/nx_fastclear.c" ] && cp "$REPO_DIR/router/nx_fastclear.c" "$INSTALL_DIR/" || true
    cp "$REPO_DIR/scripts/start-ai.sh" "$REPO_DIR/scripts/stop-ai.sh" "$INSTALL_DIR/"
  else
    "${ADB[@]}" shell "rm -rf '$STAGE' && mkdir -p '$STAGE'"
    "${ADB[@]}" push "$REPO_DIR/router/." "$STAGE/router/" >/dev/null
    "${ADB[@]}" push "$REPO_DIR/scripts/." "$STAGE/scripts/" >/dev/null
    "${ADB[@]}" push "$REPO_DIR/manifests/." "$STAGE/manifests/" >/dev/null
    if [ -d "$UI_OUT" ]; then "${ADB[@]}" push "$UI_OUT/." "$STAGE/ui/" >/dev/null; fi
    dev_sh "cp '$STAGE'/router/*.py '$INSTALL_DIR/' && ([ -f '$STAGE/router/nx_fastclear.c' ] && cp '$STAGE/router/nx_fastclear.c' '$INSTALL_DIR/' || true) && cp '$STAGE/scripts/start-ai.sh' '$STAGE/scripts/stop-ai.sh' '$INSTALL_DIR/'"
  fi
  dev_sh "chmod 755 '$INSTALL_DIR/start-ai.sh' '$INSTALL_DIR/stop-ai.sh' 2>/dev/null || true"

  # Example manifests and presets are only copied when the destination does not exist yet.
  copy_if_missing() {
    local src="$1" dst="$2"
    if dev_sh "test -e '$dst'"; then
      info "Keeping existing $dst"
    elif [ "$ON_DEVICE" -eq 1 ]; then
      cp "$src" "$dst"
    else
      dev_sh "cp '$STAGE/manifests/$(basename "$src")' '$dst'"
    fi
  }
  copy_if_missing "$REPO_DIR/manifests/models.example.ini" "$INSTALL_DIR/models.ini"
  copy_if_missing "$REPO_DIR/manifests/image-models.example.json" "$INSTALL_DIR/image-models/image-models.json"
  copy_if_missing "$REPO_DIR/manifests/video-models.example.json" "$INSTALL_DIR/video-models/video-models.json"

  if [ -f "$UI_OUT/admin/index.html" ]; then
    if [ "$ON_DEVICE" -eq 1 ]; then
      rm -rf "$INSTALL_DIR/ui.new" && mkdir -p "$INSTALL_DIR/ui.new"
      cp -r "$UI_OUT/." "$INSTALL_DIR/ui.new/"
      rm -rf "$INSTALL_DIR/ui" && mv "$INSTALL_DIR/ui.new" "$INSTALL_DIR/ui"
    else
      dev_sh "rm -rf '$INSTALL_DIR/ui' && mkdir -p '$INSTALL_DIR/ui' && cp -r '$STAGE/ui/.' '$INSTALL_DIR/ui/'"
    fi
    info "UI installed"
  elif dev_sh "test -f '$INSTALL_DIR/ui/admin/index.html'"; then
    info "Keeping the UI already installed in $INSTALL_DIR/ui"
  else
    warn "UI not installed. Build it (cd ui && npm ci && npm run build) and copy ui/out/. to $INSTALL_DIR/ui/"
  fi

  # Runtime settings consumed by start-ai.sh
  ENV_TMP=$(mktemp)
  cat > "$ENV_TMP" <<EOF
# Generated by NX-AI install.sh
NX_AI_DIR=$INSTALL_DIR
NX_PORT=$PORT
NX_LISTEN_HOST=$HOST
NX_MODE=$EFFECTIVE_MODE
NX_LLAMA_HOME=$LLAMA_DIR
NX_SD_BIN=$SD_DIR/sd-cli
NX_SD_NPU_BIN=$SD_NPU_DIR/sd-cli
NX_SD_NPU_DIR=$SD_NPU_DIR
NX_RAM_RESERVE_MB=$RAM_RESERVE_MB
NX_NPU_CACHE_TYPE_K=$NPU_CACHE_TYPE_K
NX_UFS_SWAP_PRIORITY=$UFS_SWAP_PRIORITY
NX_MAX_CONCURRENT_DOWNLOADS=$MAX_CONCURRENT
NX_UFS_SWAP_PATH=$UFS_SWAP_PATH
EOF
  if [ "$ON_DEVICE" -eq 1 ]; then
    cp "$ENV_TMP" "$INSTALL_DIR/nx-ai.env"
  else
    "${ADB[@]}" push "$ENV_TMP" "$STAGE/nx-ai.env" >/dev/null
    dev_sh "cp '$STAGE/nx-ai.env' '$INSTALL_DIR/nx-ai.env'"
  fi
  rm -f "$ENV_TMP"

  # Default max concurrent downloads, only when no download state exists yet.
  if ! dev_sh "test -e '$INSTALL_DIR/download-controls.json'"; then
    dev_sh "printf '{\\n  \"max_concurrent\": $MAX_CONCURRENT,\\n  \"items\": {}\\n}\\n' > '$INSTALL_DIR/download-controls.json'"
  fi
fi

# ---------------------------------------------------------------- binary checks
check_bin() {
  local label="$1" path="$2"
  if dev_sh "test -e '$path'" >/dev/null 2>&1; then info "$label: found $path"
  else warn "$label not found at $path (see docs/INSTALL.md)"; fi
}
check_bin "llama-server" "$LLAMA_DIR/bin/llama-server"
if [ "$DRY_RUN" -eq 0 ]; then
  dev_sh "if [ -f '$INSTALL_DIR/nx_fastclear.c' ] && [ -d '$LLAMA_DIR/lib' ]; then CC=\$(command -v clang || command -v gcc || ([ -x /data/data/com.termux/files/usr/bin/clang ] && echo /data/data/com.termux/files/usr/bin/clang) || true); if [ -n "\$CC" ]; then "\$CC" -shared -fPIC -O2 -o '$LLAMA_DIR/lib/libnx_fastclear.so' '$INSTALL_DIR/nx_fastclear.c' -ldl 2>/dev/null || true; fi; fi"
fi
check_bin "sd-cli (Vulkan/CPU)" "$SD_DIR/sd-cli"
check_bin "sd-cli (Hexagon NPU)" "$SD_NPU_DIR/sd-cli"

# ---------------------------------------------------------------- UFS swap (root)
if [ "$IS_ROOT" -eq 1 ] && [ -n "$UFS_SWAP_GB" ] && [ "$UFS_SWAP_GB" != "0" ]; then
  if root_sh "grep -q '$UFS_SWAP_PATH' /proc/swaps" >/dev/null 2>&1; then
    CUR_KB=$(root_sh "awk -v p='$UFS_SWAP_PATH' '\$1==p {print \$3}' /proc/swaps" | tr -d '\r' || echo 0)
    CUR_KB=${CUR_KB:-0}
    if is_uint "$CUR_KB" && [ "$CUR_KB" -ge $((UFS_SWAP_GB * 1024 * 1024 - 1024)) ]; then
      info "UFS swap $UFS_SWAP_PATH is already active at about ${UFS_SWAP_GB} GB or more; leaving it unchanged"
      UFS_SWAP_GB=""
    else
      die "$UFS_SWAP_PATH is active with a different size. Deactivate it manually (swapoff) before resizing; refusing to touch active swap."
    fi
  fi
fi
if [ "$IS_ROOT" -eq 1 ] && [ -n "$UFS_SWAP_GB" ] && [ "$UFS_SWAP_GB" != "0" ]; then
  SWAP_DIR=$(dirname "$UFS_SWAP_PATH")
  FREE_KB=$(root_sh "df -k '$SWAP_DIR' | tail -n 1 | awk '{print \$4}'" | tr -d '\r')
  is_uint "${FREE_KB:-x}" || die "Could not read free space on $SWAP_DIR"
  NEED_KB=$((UFS_SWAP_GB * 1024 * 1024 + 2 * 1024 * 1024))
  [ "$FREE_KB" -ge "$NEED_KB" ] || die "Not enough free space on $SWAP_DIR for a ${UFS_SWAP_GB} GB swapfile (need about $((NEED_KB / 1024)) MB including a 2 GB margin, have $((FREE_KB / 1024)) MB)"
  if confirm "Create a ${UFS_SWAP_GB} GB UFS swapfile at $UFS_SWAP_PATH (priority $UFS_SWAP_PRIORITY)?"; then
    if [ "$DRY_RUN" -eq 1 ]; then
      info "[dry-run] would create $UFS_SWAP_PATH"
    else
      root_sh "rm -f '$UFS_SWAP_PATH'"
      if ! root_sh "fallocate -l ${UFS_SWAP_GB}G '$UFS_SWAP_PATH'" 2>/dev/null; then
        root_sh "dd if=/dev/zero of='$UFS_SWAP_PATH' bs=1M count=$((UFS_SWAP_GB * 1024))"
      fi
      root_sh "chmod 600 '$UFS_SWAP_PATH' && mkswap '$UFS_SWAP_PATH' >/dev/null"
      RESOLVED_SWAP_PRIORITY=$UFS_SWAP_PRIORITY
      case "$UFS_SWAP_PRIORITY" in
        match-zram|ufs-first|zram-first)
          ZRAM_PRIORITY=$(root_sh "cat /proc/swaps" | tr -d '\r' | awk 'NR>1 && $1 ~ /zram/ {if (!found || $5+0 > z) {z=$5+0; found=1}} END {if (found) printf "%.0f\n", z; else print 32758}' || true)
          [[ "$ZRAM_PRIORITY" =~ ^-?[0-9]+$ ]] || ZRAM_PRIORITY=32758
          case "$UFS_SWAP_PRIORITY" in
            match-zram) RESOLVED_SWAP_PRIORITY=$ZRAM_PRIORITY ;;
            ufs-first)
              RESOLVED_SWAP_PRIORITY=$((ZRAM_PRIORITY + 2))
              [ "$RESOLVED_SWAP_PRIORITY" -le 32767 ] || RESOLVED_SWAP_PRIORITY=32767
              ;;
            zram-first) RESOLVED_SWAP_PRIORITY=$((ZRAM_PRIORITY - 1)) ;;
          esac
          ;;
      esac
      root_sh "swapon -p $RESOLVED_SWAP_PRIORITY '$UFS_SWAP_PATH'" || die "swapon failed for $UFS_SWAP_PATH"
      info "UFS swap active:"
      root_sh "cat /proc/swaps" || true
    fi
  fi
fi

# ---------------------------------------------------------------- zram (root)
if [ "$IS_ROOT" -eq 1 ] && [ -n "$ZRAM_GB" ]; then
  ZDEV="/dev/block/zram0"
  root_sh "test -e /sys/block/zram0/disksize" >/dev/null 2>&1 || die "zram0 not found on this device"
  if confirm "Resize zram0 to ${ZRAM_GB} GB${ZRAM_ALGO:+ ($ZRAM_ALGO)}? This briefly disables zram swap."; then
    if [ "$DRY_RUN" -eq 1 ]; then
      info "[dry-run] would reconfigure zram"
    else
      root_sh "swapoff $ZDEV 2>/dev/null || true"
      root_sh "echo 1 > /sys/block/zram0/reset"
      if [ -n "$ZRAM_ALGO" ]; then root_sh "echo $ZRAM_ALGO > /sys/block/zram0/comp_algorithm"; fi
      root_sh "echo $((ZRAM_GB * 1024 * 1024 * 1024)) > /sys/block/zram0/disksize"
      root_sh "mkswap $ZDEV >/dev/null && swapon $ZDEV" || warn "Could not re-enable zram; check /proc/swaps"
      root_sh "cat /proc/swaps" || true
    fi
  fi
fi

# ---------------------------------------------------------------- autostart (root)
if [ "$IS_ROOT" -eq 1 ] && [ "$AUTOSTART" -eq 1 ]; then
  if [ "$DRY_RUN" -eq 1 ]; then
    info "[dry-run] would install boot scripts into /data/adb/service.d"
  else
    root_sh "mkdir -p /data/adb/service.d"
    SWAP_BOOT=$(mktemp)
    {
      head -n 1 "$REPO_DIR/scripts/nx-ufs-swap.sh"
      printf "NX_SWAP_ENV_FILE='%s/nx-ai.env'\n" "$INSTALL_DIR"
      printf "NX_SWAP_DEFAULT_PATH='%s'\n" "$UFS_SWAP_PATH"
      printf "NX_SWAP_DEFAULT_PRIORITY='%s'\n" "$UFS_SWAP_PRIORITY"
      tail -n +2 "$REPO_DIR/scripts/nx-ufs-swap.sh"
    } > "$SWAP_BOOT"
    ROUTER_BOOT=$(mktemp)
    cat > "$ROUTER_BOOT" <<EOF
#!/system/bin/sh
# Start the NX-AI router on boot (generated by install.sh)
sleep 30
sh $INSTALL_DIR/start-ai.sh >/dev/null 2>&1 &
EOF
    if [ "$ON_DEVICE" -eq 1 ]; then
      if [ "$(id -u)" -eq 0 ]; then
        cp "$SWAP_BOOT" /data/adb/service.d/nx-ufs-swap.sh
        cp "$ROUTER_BOOT" /data/adb/service.d/nx-ai-autostart.sh
        chmod 755 /data/adb/service.d/nx-ufs-swap.sh /data/adb/service.d/nx-ai-autostart.sh
      else
        su -c "cp '$SWAP_BOOT' /data/adb/service.d/nx-ufs-swap.sh && cp '$ROUTER_BOOT' /data/adb/service.d/nx-ai-autostart.sh && chmod 755 /data/adb/service.d/nx-ufs-swap.sh /data/adb/service.d/nx-ai-autostart.sh"
      fi
    else
      "${ADB[@]}" push "$SWAP_BOOT" "$STAGE/nx-ufs-swap.sh" >/dev/null
      "${ADB[@]}" push "$ROUTER_BOOT" "$STAGE/nx-ai-autostart.sh" >/dev/null
      root_sh "cp '$STAGE/nx-ufs-swap.sh' /data/adb/service.d/nx-ufs-swap.sh && cp '$STAGE/nx-ai-autostart.sh' /data/adb/service.d/nx-ai-autostart.sh && chmod 755 /data/adb/service.d/nx-ufs-swap.sh /data/adb/service.d/nx-ai-autostart.sh"
    fi
    rm -f "$SWAP_BOOT" "$ROUTER_BOOT"
    info "Boot scripts installed in /data/adb/service.d (Magisk/KernelSU)"
  fi
fi

if [ "$DRY_RUN" -eq 0 ] && [ "$RUNNING" -eq 1 ] && [ "$RESTART" -eq 1 ]; then
  info "Restarting NX-AI"
  if [ "$IS_ROOT" -eq 1 ]; then
    root_sh "sh '$INSTALL_DIR/stop-ai.sh'; sh '$INSTALL_DIR/start-ai.sh'"
  else
    dev_sh "sh '$INSTALL_DIR/stop-ai.sh'; sh '$INSTALL_DIR/start-ai.sh'"
  fi
fi

cat <<EOF

NX-AI installation finished ($EFFECTIVE_MODE mode).

Start:  sh $INSTALL_DIR/start-ai.sh
Stop:   sh $INSTALL_DIR/stop-ai.sh

Open on the phone:  http://127.0.0.1:$PORT/admin/
From your LAN:      http://<phone-lan-ip>:$PORT/admin/
OpenAI API:         http://127.0.0.1:$PORT/v1/chat/completions

Put text GGUF models in $INSTALL_DIR/models/.
Docs: https://github.com/snigdho48/llama-android-npu#readme
EOF
