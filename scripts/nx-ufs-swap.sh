#!/system/bin/sh
# Auto-activate the NX-AI UFS swapfile on boot (Magisk/KernelSU service.d script).
# Default: same priority as zram, read from /proc/swaps at runtime (fallback 32758),
# so the kernel spreads swapped pages across UFS and zram.
# Read NX_* settings without executing the environment file.
[ -n "$NX_SWAP_ENV_FILE" ] || NX_SWAP_ENV_FILE=$NX_ENV_FILE
if [ -z "$NX_SWAP_ENV_FILE" ]; then
  NX_SWAP_ENV_FILE=${NX_AI_DIR:-/sdcard/Download/ai}/nx-ai.env
fi
nx_swap_env() {
  [ -f "$NX_SWAP_ENV_FILE" ] || return 0
  awk -v key="$1" 'BEGIN {sq=sprintf("%c",39)}
    {
      sub(/\r$/, "")
      line=$0
      sub(/^[ \t]+/, "", line)
      sub(/^export[ \t]+/, "", line)
      i=index(line, "=")
      if (i > 0) {
        k=substr(line, 1, i-1)
        sub(/[ \t]+$/, "", k)
        if (k == key) {
          val=substr(line, i+1)
          while (length(val)>0) {
            c=substr(val,1,1)
            if (c == " " || c == "\t" || c == "\"" || c == sq) val=substr(val,2)
            else break
          }
          while (length(val)>0) {
            c=substr(val,length(val),1)
            if (c == " " || c == "\t" || c == "\"" || c == sq) val=substr(val,1,length(val)-1)
            else break
          }
        }
      }
    }
    END { if (val != "") print val }
  ' "$NX_SWAP_ENV_FILE" 2>/dev/null
}
SWAPFILE=$NX_UFS_SWAP_PATH
[ -n "$SWAPFILE" ] || SWAPFILE=$(nx_swap_env NX_UFS_SWAP_PATH)
[ -n "$SWAPFILE" ] || SWAPFILE=$NX_SWAP_DEFAULT_PATH
[ -n "$SWAPFILE" ] || SWAPFILE=/data/local/swapfile
SWAP_SETTING=$NX_UFS_SWAP_PRIORITY
[ -n "$SWAP_SETTING" ] || SWAP_SETTING=$(nx_swap_env NX_UFS_SWAP_PRIORITY)
[ -n "$SWAP_SETTING" ] || SWAP_SETTING=$NX_SWAP_DEFAULT_PRIORITY
[ -n "$SWAP_SETTING" ] || SWAP_SETTING=match-zram
SWAP_RESERVE=$NX_MIN_FREE_MB
[ -n "$SWAP_RESERVE" ] || SWAP_RESERVE=$(nx_swap_env NX_MIN_FREE_MB)
[ -n "$SWAP_RESERVE" ] || SWAP_RESERVE=$NX_RAM_RESERVE_MB
[ -n "$SWAP_RESERVE" ] || SWAP_RESERVE=$(nx_swap_env NX_RAM_RESERVE_MB)
[ -n "$SWAP_RESERVE" ] || SWAP_RESERVE=1024
# Swap policy: match-zram/balanced (default), ufs-first, zram-first, or a numeric priority.
if [ -f "$SWAPFILE" ]; then
  [ -n "$SWAP_SETTING" ] || SWAP_SETTING=match-zram
  SWAP_SETTING=$(printf '%s' "$SWAP_SETTING" | tr 'A-Z' 'a-z')
  PRIORITY=$(awk -v s="$SWAP_SETTING" '
    NR > 1 && $1 ~ /zram/ { if (!found || $5+0 > z) { z=$5+0; found=1 } }
    END {
      if (!found) z=32758
      if (s == "ufs-first") { p=z+2; if (p > 32767) p=32767 }
      else if (s == "zram-first") p=z-1
      else if (s ~ /^-?[0-9]+$/ && s+0 >= -32768 && s+0 <= 32767) p=s+0
      else p=z
      printf "%.0f\n", p
    }' /proc/swaps 2>/dev/null)
  [ -n "$PRIORITY" ] || PRIORITY=32758

  if ! awk -v p="$SWAPFILE" 'NR>1 && $1==p {found=1} END {exit !found}' /proc/swaps 2>/dev/null; then
    swapon -p "$PRIORITY" "$SWAPFILE" 2>/dev/null || swapon "$SWAPFILE" 2>/dev/null || true
  else
    CUR=$(awk -v p="$SWAPFILE" '$1==p {print $5}' /proc/swaps 2>/dev/null)
    if [ -n "$CUR" ] && [ "$CUR" != "$PRIORITY" ]; then
      # Only swapoff when the swapfile holds < 512 MB and moving that data back leaves
      # MemAvailable comfortably above the RAM reserve (at least 1024 MB).
      SAFE=$( { cat /proc/swaps; echo '===MEMINFO==='; cat /proc/meminfo; } | awk -v p="$SWAPFILE" -v s="$SWAP_SETTING" -v reserve="$SWAP_RESERVE" '
        $0 == "===MEMINFO===" {section=1; next}
        section == 0 && $1 == p {used=$4; found=1}
        section == 0 && index($1, "zram") {zram=1}
        section == 1 && $1 == "MemAvailable:" {avail=$2; mem=1}
        END {
          numeric=(s ~ /^-?[0-9]+$/ && s+0 >= -32768 && s+0 <= 32767)
          allowed=numeric ? (s+0 > 0) : zram
          if (reserve !~ /^[0-9]+$/ || reserve+0 < 1024) reserve=1024
          if (allowed && found && mem && used < 524288 && avail-used >= (reserve+256)*1024) print 1
          else print 0
        }' 2>/dev/null)
      if [ "$SAFE" = 1 ]; then
        swapoff "$SWAPFILE" 2>/dev/null && { swapon -p "$PRIORITY" "$SWAPFILE" 2>/dev/null || swapon -p "$CUR" "$SWAPFILE" 2>/dev/null || true; }
      fi
    fi
  fi
fi
