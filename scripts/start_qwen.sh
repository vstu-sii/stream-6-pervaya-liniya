#!/bin/sh
set -eu

model=/models/qwen2.5-1.5b-instruct-q4_k_m.gguf
revision=91cad51170dc346986eccefdc2dd33a9da36ead9
checksum=6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e
size=1117320736
mode=${1:-}

if [ ! -f "$model" ]; then
    if [ "$mode" = --serve-only ]; then
        echo "Model weights are missing. Run the model preparation service."
        exit 1
    fi
    part="$model.part"
    url="https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/$revision/${model##*/}?download=true"
    for attempt in 1 2 3; do
        if [ -f "$part" ] && [ "$(stat -c %s "$part")" -eq "$size" ]; then
            break
        fi
        if curl --fail --location --silent --show-error --connect-timeout 15 \
            --speed-limit 32768 --speed-time 20 --continue-at - --output "$part" "$url"; then
            break
        fi
        echo "Model download interrupted (attempt $attempt)." >&2
    done
    if [ ! -f "$part" ] || [ "$(stat -c %s "$part")" -ne "$size" ]; then
        echo "Model download incomplete. The next Compose launch resumes it." >&2
        exit 1
    fi
    if ! printf '%s  %s\n' "$checksum" "$part" | sha256sum --check; then
        rm -f -- "$part"
        exit 1
    fi
    mv -- "$part" "$model"
else
    printf '%s  %s\n' "$checksum" "$model" | sha256sum --check
fi

if [ "$mode" = --prepare-only ]; then
    exit 0
fi

exec /opt/llama/llama-server --model "$model" --host 0.0.0.0 --port 8000 \
    --alias qwen2.5-1.5b-q4-k-m --threads 4 --ctx-size 1536 --parallel 1 --n-gpu-layers 0
