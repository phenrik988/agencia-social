#!/usr/bin/env bash
# Exemplo de cloud-init/user-data. Rode como root numa imagem com Python 3.
# JOB_CONFIG_URL e JOB_CONFIG_SHA256 vêm da resposta/integração da provedora.
# O renderer indicado por GPU_RENDER_COMMAND já deve existir na imagem.
set -Eeuo pipefail

: "${JOB_CONFIG_URL:?Defina JOB_CONFIG_URL}"

# O trap também desliga se o download, o Python ou o worker falharem no boot.
desligar() {
    read -r -a comando <<< "${GPU_SHUTDOWN_COMMAND:-shutdown -h now}"
    "${comando[@]}" || true
}
trap desligar EXIT

python3 -m pip install --quiet 'httpx>=0.27,<1.0'

WORKER_PATH="${WORKER_PATH:-/opt/agencia-social/apps/producao/gpu_worker.py}"
if [[ -n "${WORKER_SCRIPT_URL:-}" ]]; then
    install -d "$(dirname "$WORKER_PATH")"
    curl -fsSL "$WORKER_SCRIPT_URL" -o "$WORKER_PATH"
fi

python3 "$WORKER_PATH" \
    --config-url "$JOB_CONFIG_URL" \
    --sha256 "${JOB_CONFIG_SHA256:-}" \
    --no-shutdown
