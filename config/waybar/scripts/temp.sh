#!/usr/bin/env bash
set -euo pipefail
shopt -s nullglob

mode="${1:-}"

find_hwmon() {
    local driver hwmon name
    for driver in "$@"; do
        for hwmon in /sys/class/hwmon/hwmon*; do
            [[ -r "$hwmon/name" ]] || continue
            read -r name < "$hwmon/name"
            if [[ "$name" == "$driver" ]]; then
                printf '%s\t%s\n' "$hwmon" "$driver"
                return 0
            fi
        done
    done
    return 1
}

find_input() {
    local hwmon="$1"
    shift
    local label_file label target input
    for target in "$@"; do
        for label_file in "$hwmon"/temp*_label; do
            [[ -r "$label_file" ]] || continue
            read -r label < "$label_file"
            if [[ "$label" == "$target" ]]; then
                input="${label_file%_label}_input"
                if [[ -r "$input" ]]; then
                    printf '%s\n' "$input"
                    return 0
                fi
            fi
        done
    done
    if [[ -r "$hwmon/temp1_input" ]]; then
        printf '%s\n' "$hwmon/temp1_input"
        return 0
    fi
    for input in "$hwmon"/temp*_input; do
        if [[ -r "$input" ]]; then
            printf '%s\n' "$input"
            return 0
        fi
    done
    return 1
}

emit_json() {
    local icon="$1" label="$2" driver="$3" temp_c="$4" warm="$5" high="$6" critical="$7"
    local class="normal"
    if (( temp_c >= critical )); then
        class="critical"
    elif (( temp_c >= high )); then
        class="high"
    elif (( temp_c >= warm )); then
        class="warm"
    fi
    printf '{"text": "%s %d°C", "tooltip": "%s (%s): %d°C", "class": "%s"}\n' \
        "$icon" "$temp_c" "$label" "$driver" "$temp_c" "$class"
}

case "$mode" in
    cpu)
        if result=$(find_hwmon k10temp zenpower coretemp cpu_thermal acpitz); then
            IFS=$'\t' read -r hwmon driver <<< "$result"
            if input=$(find_input "$hwmon" "Tctl" "Tdie" "Package id 0"); then
                read -r raw < "$input"
                emit_json "" "CPU" "$driver" "$(( (raw + 500) / 1000 ))" 65 75 85
            fi
        fi
        ;;
    gpu)
        if result=$(find_hwmon amdgpu nouveau radeon xe i915); then
            IFS=$'\t' read -r hwmon driver <<< "$result"
            if input=$(find_input "$hwmon" "edge"); then
                read -r raw < "$input"
                emit_json "󰢮" "GPU" "$driver" "$(( (raw + 500) / 1000 ))" 65 75 85
            fi
        elif command -v nvidia-smi >/dev/null 2>&1; then
            if temp=$(nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader,nounits 2>/dev/null | head -n1); then
                if [[ "$temp" =~ ^[0-9]+$ ]]; then
                    emit_json "󰢮" "GPU" "nvidia" "$temp" 65 75 85
                fi
            fi
        fi
        ;;
    *)
        echo "Usage: $0 {cpu|gpu}" >&2
        exit 1
        ;;
esac
