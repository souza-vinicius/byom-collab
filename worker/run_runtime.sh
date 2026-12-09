#!/usr/bin/env bash
# Executa o servidor do runtime (llama-server ou sd-server) em uma janela tmux.
# Escreve vllm.pid para manter o contrato de desligamento do gateway.
set -euo pipefail

BYOM_DIR=/content/byom
export PATH="$BYOM_DIR/venv/bin:$PATH"

# Os binários CUDA do llama.cpp declaram libcudart.so.12 e libcublas.so.12. A
# imagem do Colab põe CUDA 13 no ldconfig e mantém o stack 12 dentro dos pacotes
# `nvidia-*-cu12` do Python do kernel — fora do caminho do loader do processo
# que roda por SSH. Sem esses diretórios o servidor nem abre ("error while
# loading shared libraries"). As bibliotecas do driver (libcuda.so.1) já vêm em
# LD_LIBRARY_PATH pelo sshd da VM (/usr/lib64-nvidia).
for cuda_lib in /usr/local/lib/python3*/dist-packages/nvidia/*/lib; do
  if [ -d "$cuda_lib" ]; then
    export LD_LIBRARY_PATH="$cuda_lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
  fi
done

# Os ativos `cuda-12.8` do llama.cpp trazem apenas PTX (sem SASS) para T4
# (sm_75) e A100 (sm_80). Um modelo Qwen4 + MTP já grava ~190 MiB em
# ~/.nv/ComputeCache, próximo ao teto padrão de 256 MiB do driver — estourar
# esse cache expulsa kernels e causa travamentos de 2-3 min por recompilação
# JIT no meio da sessão. 2 GiB elimina o despejo sem custo extra de VRAM.
export CUDA_CACHE_MAXSIZE="${CUDA_CACHE_MAXSIZE:-2147483648}"

echo $$ > "$BYOM_DIR/vllm.pid"
exec bash "$BYOM_DIR/runtime.cmd"
