#!/system/bin/sh
# Auto-activate the NX-AI UFS swapfile on boot (Magisk/KernelSU service.d script).
# The reference device uses a 16 GB swapfile at /data/local/swapfile.
# Priority 32767 keeps UFS swap above zram (typically 32758), so storage swap fills first and
# swapped pages leave RAM. Pages swapped to zram stay in RAM (compressed), which pushed free RAM
# under the 1 GB reserve during long-context loads.
SWAPFILE=/data/local/swapfile
PRIORITY=32767
if [ -f "$SWAPFILE" ] && ! grep -q "$SWAPFILE" /proc/swaps 2>/dev/null; then
  swapon -p "$PRIORITY" "$SWAPFILE" 2>/dev/null || swapon "$SWAPFILE" 2>/dev/null || true
fi
# Already active but below zram (for example activated earlier at a low priority): re-enable it
# above zram, but only while it holds little data (< 512 MB) so swapoff cannot flood RAM.
if [ -f "$SWAPFILE" ]; then
  CUR=$(awk -v p="$SWAPFILE" '$1==p {print $5}' /proc/swaps 2>/dev/null)
  USED=$(awk -v p="$SWAPFILE" '$1==p {print int($4/1024)}' /proc/swaps 2>/dev/null)
  ZMAX=$(awk 'NR>1 && $1 ~ /zram/ {if ($5>m) m=$5} END {print m+0}' /proc/swaps 2>/dev/null)
  if [ -n "$CUR" ] && [ "$CUR" -le "$ZMAX" ] && [ -n "$USED" ] && [ "$USED" -lt 512 ]; then
    swapoff "$SWAPFILE" 2>/dev/null && { swapon -p "$PRIORITY" "$SWAPFILE" 2>/dev/null || swapon -p "$CUR" "$SWAPFILE" 2>/dev/null || true; }
  fi
fi
