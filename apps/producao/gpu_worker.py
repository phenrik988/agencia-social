#!/usr/bin/env python3
"""Worker de exemplo para a imagem da GPU.

Baixa um job_config.json assinado por URL temporária, executa o renderer local
para cada item, faz upload presignado e confirma cada entrega por webhook HMAC.
Por padrão desliga a máquina em ``finally``; --no-shutdown é útil com bootstrap.
"""

import argparse
import hashlib
import hmac
import json
import shlex
import subprocess
import tempfile
import time
from pathlib import Path

import httpx

MAX_VIDEO_BYTES = 1024 * 1024 * 1024


def baixar_config(url, sha256_esperado):
    resposta = httpx.get(url, timeout=60, follow_redirects=True)
    resposta.raise_for_status()
    conteudo = resposta.content
    if sha256_esperado:
        encontrado = hashlib.sha256(conteudo).hexdigest()
        if not hmac.compare_digest(encontrado, sha256_esperado.lower()):
            raise RuntimeError("SHA-256 do job_config.json não confere; execução abortada.")
    config = json.loads(conteudo)
    if config.get("versao") != 1 or not isinstance(config.get("videos"), list):
        raise RuntimeError("job_config.json incompatível.")
    return config


def notificar(config, job_id, status, **extra):
    timestamp = str(int(time.time()))
    corpo = json.dumps(
        {"job_id": job_id, "status": status, **extra}, ensure_ascii=False, separators=(",", ":")
    ).encode()
    assinatura = hmac.new(
        config["webhook_secret"].encode(), timestamp.encode() + b"." + corpo, hashlib.sha256
    ).hexdigest()
    resposta = httpx.post(
        config["callback_url"],
        content=corpo,
        headers={
            "Content-Type": "application/json",
            "X-Workflow-Timestamp": timestamp,
            "X-Workflow-Signature": f"sha256={assinatura}",
        },
        timeout=30,
    )
    resposta.raise_for_status()


def renderizar(video, parametros, comando, diretorio):
    job_path = diretorio / f"{video['job_id']}.json"
    output_path = diretorio / f"{video['job_id']}.mp4"
    job_path.write_text(json.dumps({"parametros_ia": parametros, "video": video}, ensure_ascii=False), encoding="utf-8")
    argumentos = [parte.format(job=str(job_path), output=str(output_path)) for parte in shlex.split(comando)]
    subprocess.run(argumentos, check=True, shell=False)
    if not output_path.is_file():
        raise RuntimeError("O renderer terminou sem criar o MP4.")
    tamanho = output_path.stat().st_size
    if not 0 < tamanho <= MAX_VIDEO_BYTES:
        raise RuntimeError(f"MP4 vazio ou acima do limite: {tamanho} bytes.")
    return output_path, tamanho


def enviar_video(video, caminho):
    upload = video["upload"]
    with caminho.open("rb") as arquivo:
        resposta = httpx.post(
            upload["url"],
            data=upload["fields"],
            files={"file": (f"{video['job_id']}.mp4", arquivo, "video/mp4")},
            timeout=600,
        )
    if not 200 <= resposta.status_code < 300:
        raise RuntimeError(f"Storage recusou o upload: HTTP {resposta.status_code}.")


def desligar(comando):
    argumentos = shlex.split(comando or "shutdown -h now")
    if argumentos:
        subprocess.run(argumentos, check=False, shell=False)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config-url", required=True)
    parser.add_argument("--sha256", default="")
    parser.add_argument("--no-shutdown", action="store_true")
    args = parser.parse_args()

    config = None
    falhas = 0
    try:
        config = baixar_config(args.config_url, args.sha256)
        for video in config["videos"]:
            notificar(config, video["job_id"], "queued")
        with tempfile.TemporaryDirectory(prefix="video-factory-") as temporario:
            diretorio = Path(temporario)
            for video in config["videos"]:
                job_id = video["job_id"]
                try:
                    notificar(config, job_id, "rendering", progress=10)
                    caminho, tamanho = renderizar(video, config["parametros_ia"], config["render_command"], diretorio)
                    notificar(config, job_id, "rendered")
                    enviar_video(video, caminho)
                    notificar(
                        config,
                        job_id,
                        "completed",
                        storage_key=video["storage_key"],
                        size=tamanho,
                    )
                    caminho.unlink(missing_ok=True)
                except Exception as exc:
                    falhas += 1
                    print(f"Falha no job {job_id}: {exc}", flush=True)
                    notificar(config, job_id, "failed", error=str(exc)[:2000])
    finally:
        if not args.no_shutdown:
            desligar((config or {}).get("shutdown_command", "shutdown -h now"))
    return 1 if falhas else 0


if __name__ == "__main__":
    raise SystemExit(main())
