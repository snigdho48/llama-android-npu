#!/system/bin/sh
# Auto-activate the NX-AI UFS swapfile on boot (Magisk/KernelSU service.d script).
# The reference device uses a 16 GB swapfile at /data/local/swapfile.
# Priority -2 keeps UFS swap below zram, so compressed RAM swap fills first.
SWAPFILE=/data/local/swapfile
PRIORITY=-2
if [ -f "$SWAPFILE" ] && ! grep -q "$SWAPFILE" /proc/swaps 2>/dev/null; then
  swapon -p "$PRIORITY" "$SWAPFILE" 2>/dev/null || swapon "$SWAPFILE" 2>/dev/null || true
fi
