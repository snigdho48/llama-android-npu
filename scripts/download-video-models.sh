#!/system/bin/sh
# Resumable video-model downloader (runs on the phone, pulls straight from Hugging Face)
DIR="/sdcard/Download/ai/video-models"
LOG="/sdcard/Download/ai/logs/video-downloads.log"
CURL="/data/data/com.termux/files/usr/bin/curl"
[ -x "$CURL" ] || CURL="/system/bin/curl"
SHA="/data/data/com.termux/files/usr/bin/sha256sum"
[ -x "$SHA" ] || SHA="sha256sum"
export LD_LIBRARY_PATH="/data/data/com.termux/files/usr/lib"
mkdir -p "$DIR/loras" /sdcard/Download/ai/logs

log() { echo "$(date '+%H:%M:%S') $*" >> "$LOG"; }

# dl <filename> <url> <exact_size_bytes> <sha256>
dl() {
  fname="$1"; url="$2"; expected="$3"; want="$4"
  dst="$DIR/$fname"; part="$DIR/$fname.part"
  if [ -f "$dst" ]; then
    sz=$(stat -c%s "$dst" 2>/dev/null || echo 0)
    if [ "$sz" -eq "$expected" ]; then log "[SKIP] $fname ($sz bytes)"; return 0; fi
    log "[REDO] $fname has $sz bytes, expected $expected; re-downloading"
    mv "$dst" "$part"
  fi
  tries=0
  while [ $tries -lt 20 ]; do
    tries=$((tries+1))
    log "[START] $fname (attempt $tries)"
    "$CURL" -fL -C - --retry 5 --retry-delay 5 --connect-timeout 30 --speed-limit 10240 --speed-time 120 -o "$part" "$url" >> "$LOG" 2>&1
    rc=$?
    sz=$(stat -c%s "$part" 2>/dev/null || echo 0)
    if [ "$rc" -eq 0 ] && [ "$sz" -eq "$expected" ]; then
      got=$("$SHA" "$part" | cut -d' ' -f1)
      if [ -n "$want" ] && [ "$got" != "$want" ]; then
        log "[BADSHA] $fname got $got want $want; restarting from scratch"
        rm -f "$part"; continue
      fi
      mv "$part" "$dst"
      log "[DONE] $fname ($sz bytes, sha256 $got)"
      return 0
    fi
    # HTTP 416 = part already complete but curl failed to finalize; check size
    if [ "$sz" -gt "$expected" ]; then log "[TOOBIG] $fname $sz > $expected; restarting"; rm -f "$part"; fi
    log "[RETRY] $fname rc=$rc size=$sz/$expected"
    sleep 10
  done
  log "[FAIL] $fname"
  return 1
}

log "=== Starting video model downloads ==="
# Shared components
dl "wan2.2_vae.safetensors" "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan2.2_vae.safetensors" 1409400960 e40321bd36b9709991dae2530eb4ac303dd168276980d3e9bc4b6e2b75fed156
dl "wan_2.1_vae.safetensors" "https://huggingface.co/Comfy-Org/Wan_2.1_ComfyUI_repackaged/resolve/main/split_files/vae/wan_2.1_vae.safetensors" 253815318 2fc39d31359a4b0a64f55876d8ff7fa8d780956ae2cb13463b0223e15148976b
# Lightweight: Wan2.1 T2V 1.3B
dl "Wan2.1-T2V-1.3B-Q8_0.gguf" "https://huggingface.co/samuelchristlie/Wan2.1-T2V-1.3B-GGUF/resolve/main/Wan2.1-T2V-1.3B-Q8_0.gguf" 1535768800 30a44f695b4275a915810120360d6fd26152ec303c2226b5152ec33a93c380e4
dl "umt5-xxl-encoder-Q5_K_M.gguf" "https://huggingface.co/city96/umt5-xxl-encoder-gguf/resolve/main/umt5-xxl-encoder-Q5_K_M.gguf" 4145878880 eaea358bb438c5d211721a4feecc162000e3636e9cb96f51e216f1f44ebd12ce
# Best quality that fits: Wan2.2 TI2V 5B (T2V + I2V)
dl "Wan2.2-TI2V-5B-Q8_0.gguf" "https://huggingface.co/QuantStack/Wan2.2-TI2V-5B-GGUF/resolve/main/Wan2.2-TI2V-5B-Q8_0.gguf" 5400179040 57bece983817ab2f957546683bb670f13be7d99022d45674840cd999a050ea8f
# Fast: FastWan 3-step and Turbo 4-step (both Wan2.2 TI2V 5B architecture)
dl "FastWan2.2-TI2V-5B-q8_0.gguf" "https://huggingface.co/Green-Sky/FastWan2.2-TI2V-5B-FullAttn-GGUF/resolve/main/FastWan2.2-TI2V-5B-q8_0.gguf" 5412844128 b62f50ff87c4dfa2910c6883d45015e05b709366581698b302e259e7f25c9208
dl "Wan2_2-TI2V-5B-Turbo-Q6_K.gguf" "https://huggingface.co/hum-ma/Wan2.2-TI2V-5B-Turbo-GGUF/resolve/main/Wan2_2-TI2V-5B-Turbo-Q6_K.gguf" 4216494816 bca1319bae8783c6e7663d82f7b929e1c009961260766ce1f0f60dfd65c29de6
# Uncensored: NSFW LoRA for the 5B (T2V+I2V) and Rapid AIO NSFW 14B (I2V, 4-step)
dl "loras/NSFW-Anime-wan-5B_3.0Pro_lora_rank_128.safetensors" "https://huggingface.co/Hobbidy/NSFW-Anime-wan-5B_3.0Pro_lora_rank_128/resolve/main/NSFW-Anime-wan-5B_3.0Pro_lora_rank_128.safetensors" 660873360 34221300dfbff08932ea6aab2efbd25e74b8cbfdb0987ffaa57569a957446a1f
dl "wan2.2-i2v-rapid-aio-v10-nsfw-Q4_K_S.gguf" "https://huggingface.co/desirel/WAN2.2-14B-Rapid-AllInOne-GGUF-NSFW-v10/resolve/main/wan2.2-i2v-rapid-aio-v10-nsfw-Q4_K_S.gguf" 9945474816 5e2d1506fcf581ec8ce0ef884d89340acc322b9a1644e17c74f6eac6c12a9b49
# Optional larger: Wan2.1 T2V 14B
dl "wan2.1-t2v-14b-Q3_K_M.gguf" "https://huggingface.co/city96/Wan2.1-T2V-14B-gguf/resolve/main/wan2.1-t2v-14b-Q3_K_M.gguf" 7648959104 3932a51f6e9d283b2185dd316a48c620ba1a0e8affcba4a9476f36cbd2d4f7c9
log "=== All video model downloads finished ==="
