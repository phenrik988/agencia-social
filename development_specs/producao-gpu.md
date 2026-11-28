# Workflow de Produção · GPU externa

## Fluxo

1. **Input:** upload de CSV UTF-8/XLSX (máx. 5 MB e 200 roteiros). Cabeçalhos: `roteiro` obrigatório; `titulo` e `prompt_imagem` opcionais.
2. **Ativos:** perfil, voz, estilo, avatar e prompt base. O prompt base é combinado com o prompt da linha.
3. **Comando:** o worker do Django gera `job_config.json`, salva em `producao/jobs/` no S3/R2 e chama a API da provedora para ligar a GPU.
4. **GPU:** a máquina baixa o manifesto, renderiza cada item e envia `queued`, `rendering`, `rendered`, `completed` ou `failed` por webhook.
5. **Entrega:** a GPU faz upload presignado direto ao S3/R2. O Dashboard faz HEAD + leitura dos magic bytes, valida tipo/tamanho/cota, cria um `MediaAsset` e libera download e uso na Biblioteca/postagem.

O Dashboard nunca renderiza vídeo. A rota ocupa toda a viewport à direita da sidebar, sem container, margens, padding ou scroll de página. A composição segue as referências PicGen: Outfit local, fundo `#0d0d0d`, cards com painéis internos, acentos `#6DB5FF`/`#FEFA3D`/`#FF5DE7`, nós distribuídos livremente, conexões Bézier e dock vertical. O canvas possui arrasto, pan/zoom e posições persistidas no navegador. Título, status, zoom e mensagens são overlays; Jobs recentes abrem em painel retrátil e a fila de vídeos fica no drawer de Storage. Um `fetch` JSON a cada 5 segundos atualiza somente estados e progresso, sem redesenhar o canvas; os webhooks atualizam o banco em tempo real.

No canvas, gire a roda do mouse para aproximar ou afastar no ponto do cursor. O zoom acompanha a intensidade da rolagem, sem precisar de Ctrl ou ⌘; os painéis laterais mantêm a rolagem normal.

## Configuração

Obrigatórias para enviar um lote:

```dotenv
STORAGE_BACKEND=s3
APP_URL=https://studio.exemplo.com
GPU_API_URL=https://provedora.exemplo.com/v1/instances
GPU_API_TOKEN=...
GPU_RENDER_COMMAND=python /opt/video-factory/render.py --job {job} --output {output}
GPU_SHUTDOWN_COMMAND=shutdown -h now
GPU_API_TIMEOUT=60
PRODUCAO_UPLOAD_URL_EXPIRE=21600
```

`APP_URL` precisa ser alcançável pela GPU. O job e as planilhas ficam fora de `PUBLIC_MEDIA_PREFIXES`. O token da provedora não entra no manifesto. O manifesto contém um segredo HMAC exclusivo do lote e URLs temporárias; portanto, o objeto precisa permanecer privado.

## API da provedora

`POST GPU_API_URL` com `Authorization: Bearer ...` e `Idempotency-Key: <lote UUID>`:

```json
{
  "job_id": "uuid-do-lote",
  "job_config_url": "https://s3/...assinada",
  "job_config_sha256": "sha256-do-conteudo",
  "callback_url": "https://studio.exemplo.com/webhooks/producao/gpu/<lote UUID>/",
  "shutdown_after_upload": true
}
```

Resposta 2xx aceita `{"instance_id":"..."}` ou `{"id":"..."}`. A provedora deve iniciar a instância com `JOB_CONFIG_URL` e `JOB_CONFIG_SHA256` e executar `apps/producao/gpu_bootstrap.sh`. Não há retry automático: após timeout, uma nova tentativa exige outro lote para não arriscar duas instâncias cobrando ao mesmo tempo.

## Contrato do renderer

O worker escreve um JSON por vídeo e substitui `{job}` e `{output}` no `GPU_RENDER_COMMAND`. O comando é dividido com `shlex` e executado sem shell. O renderer deve:

1. Ler `parametros_ia` e `video` do arquivo `{job}`.
2. Criar um MP4 não vazio em `{output}`.
3. Retornar exit code zero somente após concluir o arquivo.

O renderer e seus modelos precisam estar na imagem da GPU; não fazem parte deste repositório.

## Worker e bootstrap

Dependência de rede do worker: `httpx`. O bootstrap instala esse pacote.

```bash
python3 apps/producao/gpu_worker.py \
  --config-url "$JOB_CONFIG_URL" \
  --sha256 "$JOB_CONFIG_SHA256"
```

`apps/producao/gpu_bootstrap.sh` aceita:

- `JOB_CONFIG_URL` (obrigatória);
- `JOB_CONFIG_SHA256` (recomendada);
- `WORKER_PATH` (padrão `/opt/agencia-social/apps/producao/gpu_worker.py`);
- `WORKER_SCRIPT_URL` (opcional, para baixar o worker);
- `GPU_SHUTDOWN_COMMAND` (padrão `shutdown -h now`).

O worker desliga em `finally`. No bootstrap, o worker usa `--no-shutdown` e um `trap EXIT` garante o desligamento inclusive se o Python falhar antes de iniciar. Para testes locais, use `--no-shutdown`.

## Webhook

Cada chamada usa o corpo JSON compactado, Unix timestamp e:

```text
X-Workflow-Timestamp: <unix>
X-Workflow-Signature: sha256=<HMAC-SHA256(secret, timestamp + "." + raw_body)>
```

O Dashboard rejeita timestamp com mais de 5 minutos, assinatura inválida, job de outro lote e `storage_key` diferente daquela presignada. Exemplos:

```json
{"job_id":"uuid-do-item","status":"rendering","progress":45}
{"job_id":"uuid-do-item","status":"rendered"}
{"job_id":"uuid-do-item","status":"completed","storage_key":"media_library/2026/11/arquivo.mp4","size":123456}
{"job_id":"uuid-do-item","status":"failed","error":"motivo"}
```

`completed` só confirma entrega se o objeto existir e passar na validação da Biblioteca. Objeto ausente retorna `409`; tipo inválido, `422`; cota excedida, `413`. Mensagens antigas não rebaixam um item já renderizado, entregue ou falho.
