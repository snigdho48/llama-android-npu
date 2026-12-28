#!/system/bin/sh
DIR="/sdcard/Download/ai/image-models"
LOG="/sdcard/Download/ai/logs/image-downloads.log"
CURL="/data/data/com.termux/files/usr/bin/curl"
[ -x "$CURL" ] || CURL="/system/bin/curl"
export LD_LIBRARY_PATH="/data/data/com.termux/files/usr/lib"
mkdir -p "$DIR" /sdcard/Download/ai/logs

dl() {
  local fname="$1"
  local url="$2"
  local expected="$3"
  local dst="$DIR/$fname"
  local part="$DIR/$fname.part"
  if [ -f "$dst" ]; then
    local sz=$(stat -c%s "$dst" 2>/dev/null || echo 0)
    if [ "$sz" -ge "$expected" ]; then
      echo "$(date '+%H:%M:%S') [SKIP] $fname ($sz bytes)" >> "$LOG"
      return 0
    fi
  fi
  echo "$(date '+%H:%M:%S') [START] $fname" >> "$LOG"
  "$CURL" -fL -C - --retry 5 --retry-delay 5 --connect-timeout 30 -o "$part" "$url" >> "$LOG" 2>&1
  if [ $? -eq 0 ]; then
    mv "$part" "$dst"
    echo "$(date '+%H:%M:%S') [DONE] $fname ($(stat -c%s "$dst" 2>/dev/null) bytes)" >> "$LOG"
  else
    echo "$(date '+%H:%M:%S') [FAIL] $fname" >> "$LOG"
  fi
}

echo "$(date '+%H:%M:%S') === Starting image model downloads ===" >> "$LOG"
# 1. Z-Image-Turbo first (fastest to complete & test: ~6.24 GiB total)
dl "ae.safetensors" "https://huggingface.co/Comfy-Org/z_image_turbo/resolve/main/split_files/vae/ae.safetensors" 300000000
dl "Qwen3-4B-Instruct-2507-Q4_K_M.gguf" "https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve/main/Qwen3-4B-Instruct-2507-Q4_K_M.gguf" 2400000000
dl "z_image_turbo-Q4_K.gguf" "https://huggingface.co/leejet/Z-Image-Turbo-GGUF/resolve/main/z_image_turbo-Q4_K.gguf" 3800000000
# 2. SDXL-Lightning 4-step (single-file: 6.46 GiB)
dl "sdxl_lightning_4step.safetensors" "https://huggingface.co/ByteDance/SDXL-Lightning/resolve/main/sdxl_lightning_4step.safetensors" 6900000000
# 3. Shared FLUX encoders + Chroma (uncensored)
dl "clip_l.safetensors" "https://huggingface.co/comfyanonymous/flux_text_encoders/resolve/main/clip_l.safetensors" 240000000
dl "t5-v1_1-xxl-encoder-Q4_K_M.gguf" "https://huggingface.co/city96/t5-v1_1-xxl-encoder-gguf/resolve/main/t5-v1_1-xxl-encoder-Q4_K_M.gguf" 2800000000
dl "Chroma1-HD-Q4_0.gguf" "https://huggingface.co/silveroxides/Chroma-GGUF/resolve/main/Chroma1-HD/Chroma1-HD-Q4_0.gguf" 5400000000
# 4. FLUX.1-Kontext-dev (image+text editing)
dl "flux1-kontext-dev-Q4_K_S.gguf" "https://huggingface.co/QuantStack/FLUX.1-Kontext-dev-GGUF/resolve/main/flux1-kontext-dev-Q4_K_S.gguf" 6700000000
echo "$(date '+%H:%M:%S') === All image model downloads finished ===" >> "$LOG"
