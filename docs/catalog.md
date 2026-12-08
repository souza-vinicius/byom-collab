---
type: Architecture
title: VRAM Budget and GPU Eligibility
description: How byom decides whether a model variant fits a GPU — weights, vision projector, runtime allowance, dtype-aware KV cache (heuristic or per-architecture, including the Qwen4 QSA indexer), DSpark drafter or embedded MTP, the Qwen4 engram read from SSD, and the mandatory headroom. Includes the `strata` runtime, whose packs are one file each rather than a GGUF plus drafter.
tags: [vram, catalog, quantizacao, kv-cache, gpu, dspark, strata, qwen4, engram, mtp]
status: stable
generated: { by: hermes/deepseek-v4.1-flash, at: 2026-12-07T22:30:00Z }
sources:
  - id: catalog-module
    resource: /src/byom/catalog.py
    title: Single GPU/model catalog, VRAM math and fit decisions
  - id: profiles
    resource: /src/byom/profiles
    title: TOML profiles that pin GPU, context and runtime per model
  - id: worker
    resource: /worker/build_vllm_command.py
    title: Runtime argv, including the DSpark draft flags and the Strata run config
  - id: prepare
    resource: /worker/prepare_runtime.py
    title: Pinned downloads, pack checksum verification and the NVIDIA driver check
  - id: inkling-config
    resource: https://huggingface.co/thinkingmachines/Inkling-2-Mini/raw/main/config.json
    title: Inkling 2 Mini official config.json (num_hidden_layers, local_layer_ids, sliding_window_size)
  - id: strata-card
    resource: https://huggingface.co/strata-engine/Inkling-2-Mini-Strata
    title: Inkling 2 Mini packs for the Strata engine (Apache-2.0, base_model thinkingmachines/Inkling-2-Mini)
  - id: strata-release
    resource: https://github.com/Niko1221/Strata/releases/tag/v0.2.23
    title: Strata v0.2.23 release (control 0.1.70 + strata-inkling 0.1.70, min_driver 575.51)
  - id: log-2026-11-24
    resource: /log.md
    title: Update log with the revalidated per-profile table
  - id: turbo-uncensored
    resource: /qwen-image-turbo-uncensored.md
    title: Turbo Uncensored pipeline, fixed sigma schedule and its two profiles
  - id: turbo-card
    resource: https://huggingface.co/AtomicChat/Qwen-Image-2.1-Turbo-GGUF
    title: AtomicChat Turbo GGUFs, the 8-step schedule and the pinned sd.cpp build requirements
  - id: qwen4-config
    resource: https://huggingface.co/Qwen/Qwen4-35B-A3B/raw/main/config.json
    title: Qwen4-35B-A3B official config.json (40 layers, 10 full attention, KV heads, QSA indexer)
  - id: qwen4-unsloth
    resource: https://unsloth.ai/docs/models/qwen4
    title: Unsloth Qwen4 guide (engram on SSD, MTP depth, sampling, vision projector)
  - id: qwen4-atomic
    resource: https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF
    title: AtomicChat Qwen4 uncensored GGUFs (Apache-2.0, top-1/KL table, PLE tensor per file)
  - id: llama-b13054
    resource: https://github.com/ggml-org/llama.cpp/releases/tag/b13054
    title: llama.cpp b13054, first release with qwen4exp, --load-mode and --lazy-mode
  - id: chatrlabs
    resource: https://huggingface.co/chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized
    title: ChatR Labs Omni uncensored GGUFs (Qwen-Image-2.1 base, rank-128 adapter, Qwen research license)
---

# VRAM Budget and GPU Eligibility

`check_fit(model, variant, gpu, context)` is the single place that answers "cabe?".
The number it prints is a sum of five things, each from a different source:[^catalog-module]

1. **pesos** — `Variant.memory_gib`, sempre em GiB, sempre derivado dos bytes
   publicados no repositório do modelo (não da estimativa da página). Um quant
   que não existe no repositório não pode aparecer: `prepare_runtime.match_file`
   levanta `ValueError: No model file matches` antes de qualquer download.
2. **visão** — `Variant.vision_gib`, o tamanho do `mmproj` que o padrão do perfil
   realmente resolve (Inkling 0,65 GiB; Gemma 26B/31B ~1,11 GiB; Qwen4 0,84 GiB;
   Muse 3,58 GiB; perfis de imagem 1,08 GiB). Projetor ausente = 0.
3. **runtime** — `RUNTIME_RESERVE_GIB = 2`, reserva fixa para pesos do
   interpretador, contextos CUDA e buffers do servidor.
4. **KV** — `kv_cache_gib(max_model_len, model, ...)`: proporcional ao contexto
   servido e **ao dtype que o argv realmente pede** (`KV_CACHE_DTYPE_FACTORS =
   {"fp8": 0.5, "int8": 0.5, "fp16": 1.0, "f16": 1.0}`). Perfis vLLM herdam
   `fp8` (`--kv-cache-dtype fp8`); llama-cpp fica em f16; perfis de imagem não
   têm KV; `strata` herda `fp8` (`--kv fp8` do engine, 1 byte por elemento).
5. **drafter** — `catalog.drafter_gib(worker)`: 0,47 GiB quando o `[worker]`
   declara `dspark = true`, porque o llama-server carrega o drafter ao lado do
   modelo (`--model-draft`). O MTP do Qwen4 vem embutido no GGUF
   (`[worker.spec] type = "draft-mtp"`), então custa 0 e não emite
   `--model-draft`. Sem `dspark` e sem drafter separado, zero.

A aprovação exige folga de verdade:[^log-2026-11-24]

```
vram_headroom_gib(vram) = max(1.0, 5% de vram)
fits  <=>  required + headroom  <  vram
```

`<` e não `<=`: ficar exatamente no limite (14,0 de required + 1,0 de folga =
15,0 de 15,0 GiB na T4) é justamente o caso que a folga existe para reprovar.
A mensagem de recusa cita cada parcela (`pesos`, `runtime`, `KV`, `visão`,
`drafter`) para que o ajuste seja aritmético, não por tentativa.

## KV: heurístico ou arquitetura

O padrão continua sendo o heurístico `KV_CACHE_GIB_PER_32K = 2` GiB por 32K em
f16, com piso de 1 GiB. Ele é conservador de propósito e **superestima** modelos
com atenção híbrida, em que a maioria das camadas para de crescer numa janela.

Quem declara `ModelEntry.kv_shape` (`KvProfile`, com `source` + `checked_at` de
um `config.json` oficial) sai do heurístico e passa a usar:

```
(2 × kv_heads × head_dim + indexer_rows × indexer_head_dim) × bytes × (layers_full × ctx + layers_local × min(ctx, window))
```

O termo `indexer_rows × indexer_head_dim` é o cache auxiliar do índice QSA do
Qwen4, pago só nas camadas de atenção completa; vale 0 nos modelos sem índice.

arredondado **para cima** no centésimo, com `bytes` do dtype nativo do config
multiplicado pelo fator do `kv_cache_dtype` do runtime (fp8 = metade). O Inkling
2 Mini é o caso medido: `text_config` com 24 camadas, `local_layer_ids` de 20
entradas (4 completas + 20 com janela de 1024), 8 heads de KV e `head_dim` 128 —
16 KiB por token nas completas e 80 MiB fixos nas locais. Em f16: 16K = 0,33 GiB,
32K = 0,58, 64K = 1,08, 128K = 2,08 — contra 1, 2, 4 e 8 do heurístico.[^inkling-config]

O Qwen4-35B-A3B tem `full_attention_interval = 4` em 40 camadas: 10 completas e
30 lineares (estado recorrente fixo), 2 heads de KV e `head_dim` 256 — 2 KiB por
token por camada completa, 20 KiB/token nas 10. O índice QSA acrescenta uma
cache MQA de 1 cabeça × 128 dimensões em **duas** linhas por célula (chave crua
+ chave agrupada do k-pool), 512 B por camada e **5 KiB/token** nas 10. Total:
**25 KiB/token**; 32K = 0,79 GiB, 64K = 1,57, 128K = 3,13, 256K = 6,25,
512K = 12,50 e 1M = 25,00.[^qwen4-config]

A interface não esconde a diferença: a tela de detalhe do perfil mostra
`Cache KV` com o valor, o dtype e a procedência (`catalog.kv_shape_note`) — a
URL e a data quando o número é medido, ou a palavra "heurístico" quando não é.

## DSpark

`[worker] dspark = true` faz `prepare_runtime` baixar `drafter_pattern` e
`build_llama_args` emitir `--model-draft <manifest["drafter"]> --spec-type
draft-dspark --spec-draft-n-max 3 --n-gpu-layers-draft 99`.[^worker] O perfil
que liga o campo entra no orçamento com os 0,47 GiB do drafter em todo lugar
que chama `check_fit`: `check_compatibility`, `byom models --gpu`, a TUI e
`scripts/vram_table.py`. `available_profiles` recusa `dspark = true` sem
`drafter_pattern` antes de qualquer download.

O perfil embarcado é `inkling-2-mini-ad-q6k-dspark` (AD-Q6_K, 128K, A100-40,
27,35 GiB + 2,0 de folga). Ele fixa o build oficial **b12800**
(`v1.1.0-dev`, `--spec-type draft-dspark`), porque o PR #32218 foi mergeado em
2026-11-24 e entrou na **v1.1.0**: o fork do PR e o workflow de build que o
byom mantinha deixaram de existir. O drafter vem do mesmo `model_repo` dos
pesos (a resolução é por padrão dentro de `model_repo`), com 503.857.696 B.

## Engram em SSD e MTP embutido (Qwen4)

O Qwen4-35B-A3B não é um GGUF comum: 20B dos 35B são um **engram** de n-gram
embeddings (`per_layer_token_embd.weight`) que a Unsloth publica num shard
separado, e o llama.cpp o lê do SSD sob demanda em vez de manter os 10,73–20,29
GiB residentes na VRAM.[^qwen4-unsloth] Por isso `Variant.memory_gib` cobra só os
pesos residentes: o shard 1 da Unsloth ou o total do arquivo AtomicChat menos o
tensor PLE (medido na soma dos tensores do header GGUF, 2026-12-07).[^qwen4-atomic]
O orçamento continua sendo o mesmo `required_vram_gib`; o que muda é o que entra
na parcela "pesos".

O perfil declara três campos de `[worker]`, todos validados por
`available_profiles` antes de qualquer download:

```toml
load_mode = "mmap"          # --load-mode mmap
lazy_mode = "on"            # --lazy-mode on (exige mmap)
override_tensor = ["per_layer_token_embd=CPU"]  # -ot por padrão
```

`--lazy-mode on|auto` sem `--load-mode mmap` é recusado; o mesmo vale para
`override_tensor` vazio ou sem `=`. O argv monta, em `build_llama_args`, os três
campos nessa ordem e mantém MTP e sampling depois deles.[^worker]

O MTP do Qwen4 é **embutido no GGUF**: o perfil usa `[worker.spec]` com
`type = "draft-mtp"` e `n_max = 2`, e o argv emite `--spec-type draft-mtp
--spec-draft-n-max 2` sem `--model-draft`. `catalog.drafter_gib` devolve 0, então
nenhum shard extra entra na conta. O build fixado é **b13054** (2026-12-07), o
primeiro release com o arch `qwen4exp` (PR #33626, mergeado em 2026-12-03) e com
as flags de engram; o asset `llama-b13054-bin-ubuntu-cuda-12.8-x64.tar.gz` tem
230.490.169 B e `sha256 fbdf1093517d2927b5c1352aafaf57ea04aa37c79ecd71a98eac02fd4cdddbfe`.[^llama-b13054]

Em GGUF dividido, `model_patterns` resolve **um arquivo por padrão** (o primeiro
match), não o glob inteiro; os perfis listam explicitamente os dois shards e
`main_pattern` aponta para o `-00001-of-00002.gguf`. O llama.cpp encontra o
shard 2 no mesmo diretório. Os oito perfis do catálogo cobrem IQ4_XS/Q3/Q4/Q6
da Unsloth e AD-IQ3_S/AD-IQ4_XS/AD-Q4_K_M/AD-Q6_K da AtomicChat, de 32K na L4
a 1M na A100-80.

## Imagem: Omni Uncensored (ChatR Labs)

O `qwen-image-2.1-omni-uncensored` é um caso de runtime `image` que NÃO usa
`KvProfile`: a conta é a soma de pesos de três arquivos (denoiser GGUF + encoder
de texto + VAE) mais `IMAGE_VISION_GIB = 1.08` e o runtime fixo. A ChatR Labs
publica o Omni como adaptador rank-128 em LoRA 1.0 sobre `Qwen/Qwen-Image-2.1`,
vendido só como pesos quantizados; o encoder de texto, o processador e o VAE vêm
do repo base.[^chatrlabs]

| Variante | Denoiser (B) | + encoder 4,68 GiB + VAE 0,63 GiB | GPU mínima |
| --- | ---: | ---: | :--- |
| `q4km` (Q4_K_M) | 4.474.346.272 | 9,48 GiB | T4 |
| `q8` (Q8_0) | 7.687.183.136 | 12,47 GiB | L4 |

Com +1,08 de visão + 2 de runtime: q4km = 13,56 ≤ 15 GiB da T4; q8 = 16,75
≤ 24 GiB da L4. O repositório também publica Q4_0, Q5_K_M, Q6_K e BF16 (sem
perfil no catálogo) e LoRAs Turbo de 8/4 passos em arquivos separados.

**Licença**: o card declara `license: other`, `license_name: qwen-research`;
o texto é a Qwen RESEARCH LICENSE AGREEMENT, **não comercial**. Uso comercial
exige licença separada do Qwen. O `ModelEntry.notes` registra isso e o
`provider` é `ChatR Labs`, não Qwen.

## Agenda de geração (`generation_defaults`)

`ModelEntry.generation_defaults` guarda os valores documentados do checkpoint,
nunca um `steps` solto no perfil. `steps` e `guidance` são obrigatórios;
`sample_method` e `custom_sigmas` são opcionais e existem porque o
Qwen-Image-2.1 Turbo é destilado para **8 passos, CFG 1, euler e uma lista fixa
de 9 sigmas**.[^turbo-card] O gateway mapeia os quatro para
`sample_params.sample_steps`, `guidance.txt_cfg`, `sample_method` e
`custom_sigmas` dentro de `sd_cpp_extra_args` em
`POST /v1/images/generations`; com uma lista de sigmas, o
número de passos reais é a contagem de sigmas menos um. Sem a lista, o
stable-diffusion.cpp usa a agenda do Qwen-Image-2.1 (25 passos) e a imagem sai
diferente. O Qwen-Image-2.1 original continua em 25/1; o Turbo tem entrada
própria e dois perfis, um por par encoder + denoiser (AD-Q4_K na T4, Q8_0 na
L4).[^turbo-uncensored]

## Runtime `strata` (packs `.strata`)

`strata-engine/Inkling-2-Mini-Strata` não publica GGUF nem safetensors: publica
um pack `.strata` por tamanho de card, no container do engine **Strata**
(`github.com/Niko1221/Strata`, MIT). O byom serve isso com o runtime próprio
`strata`, no mesmo molde do sd-server: binário fixado + pesos baixados + argv
montado.[^strata-card]

| Pack | Bytes (tree do HF, revisão `5623ceb`, 2026-11-27) | GiB | Card recomendado |
| --- | ---: | ---: | --- |
| `Inkling-2-Mini-SQ-10.strata` | 10.471.526.400 | 9,75 | 12 GiB |
| `Inkling-2-Mini-SQ-15.strata` | 14.348.316.672 | 13,36 | 16 GiB |
| `Inkling-2-Mini-SQv2-20.strata` | 19.374.768.128 | 18,04 | 24 GiB |
| `Inkling-2-Mini-Vision.strata` (não usado) | 636.526.592 | 0,59 | leitor de imagem |

Componentes pinados, da release **v0.2.23** (publicada em 2026-11-27T18:43:32Z,
`sha256` conferido com `sha256sum` nos dois tarballs):[^strata-release]

```
control  strata-control-0.1.70-linux-x86_64.tar.gz              94.828.716 B
         sha256 f38d85bd5bd19393808e2bd0c7867e34c4fed968065371d77f37c11c451eeb6a
engine   strata-inkling-0.1.70-linux-x86_64-cuda-cuda12.tar.gz  655.962.569 B
         sha256 cc078a9cf15e5e738a0396973748cbab352aed5f9cdf3a892802dfd407c6e526
```

O engine roda **Strata 0.2.23+**: é a versão do `control` que lê o layout
`.strata` **v1.1** (16 KiB-aligned) do pack SQv2-20 e passa `--native` ao
binário. O tarball do engine é achatado e **fica inteiro** no disco — o
executável resolve `libcublas.so.12` (105.140.976 B), `libcublasLt.so.12`
(749.210.000 B), `libcudart.so.12` e `libgomp.so.1` pelo próprio diretório, e é
por isso que o pacote tem 655.962.569 B.

`engine-component.json` declara `min_driver.nvidia = "575.51"`, `backend: cuda`,
`build_id ebda56cbaa19+cuda12.9` e `archs` sm_60..sm_120 (T4 = sm_75, A100 =
sm_80/86, L4 = sm_89). O `strata-feed.json` assinado da mesma release confirma
575.51 para o cuda12 e 580.65 para o cuda13 (461.245.704 B, não usado). Por isso
`prepare_runtime` consulta `nvidia-smi --query-gpu=driver_version` **antes de
qualquer download** e recusa o perfil com mensagem explícita quando o driver é
mais velho: um engine que se recusa a subir depois de 10 GiB baixados custaria a
sessão do Colab.[^prepare]

Como o argv é montado:[^worker]

```
<control>/python/bin/python3 -m serve.server --engine strata \
    --config <BYOM_DIR>/strata-<model>.json --host 127.0.0.1 \
    --port <vllm_port> --offline
```

O JSON é o run config que o próprio `control` lê (`exe`, `args`, `cwd`,
`model_name`, `log`, `tokenizer`, `arch`); `args` sai como
`--native <pack> --max-context <N> --kv <dtype> --parallel 1` mais o
`[worker] run_config_extra`, se o perfil declarar. `arch = "inkling2_loop"` é o
que faz o `serve` tratar o engine como Inkling (`serve/inkling_kind.py`), e o
`runtime.cmd` começa com `cd <control>` porque `-m serve.server` resolve `serve`
e `strata_control` pelo cwd.

O tokenizer é o único ponto que **não** funciona só com o pack. O
`serve/server.py` gera o `vocab.json` em três passos, e no 0.1.70 os dois
primeiros falham (medido com o SQ-10 real em 2026-11-27): ler o manifest do
`.strata` exige `zstandard`, que o CPython embarcado não tem ("this Python
cannot read zstd"), e `strata-inkling --export-tokenizer` devolve
`tokenizer_json: 0 bytes` (o pack não traz a seção). O que funciona é o passo 2:
`tokenizer.json` **e** `chat_template.jinja` ao lado do pack, de onde o servidor
monta `vocab.json`/`merges.txt`/`token_type.json` na primeira subida. Por isso
`prepare_runtime` baixa os dois do próprio repo do pack e o run config aponta
`tokenizer` para `<BYOM_DIR>/strata-tokenizer` (diretório gravável; o default do
control, `<control>/pack/full/tokenizer`, não existe no tarball).

Duas divergências de fonte, resolvidas com o binário na mão (2026-11-27):

1. **`--kv`.** A tabela de `docs/TERMINAL_LAUNCH.md` do control diz
   `int8 (default), q4_0, k8v4, fp16`, mas o engine 0.1.70 responde
   `unknown --kv value 'int8' (expected: auto, fp8, fp16, k8v8, k8v4)` — `int8`
   é formato do launcher/Qwen, não do Inkling (`strata_cli/launch/settings.py`,
   `INKLING_KV_MODES_CUDA`). O perfil declara `kv_cache_dtype = "fp8"` (1 byte
   por elemento, o mesmo 8 bits do `int8` do launcher, fator 0,5) e o argv emite
   `--kv fp8`; `available_profiles` recusa `int8`, `k8v8`, `k8v4` e `q4_0`.
2. **`SHA256SUMS.txt`.** O arquivo da revisão `5623ceb` tem 377 B e lista quatro
   packs — SQ-10, SQ-15, SQ-20 (o legado) e o de visão —, **não** o SQv2-20.
   `prepare_runtime` confere contra a linha do sums quando ela existe e, quando
   não existe, contra o `lfs.oid` do tree do HF (que **é** o sha256 do conteúdo:
   bate com o sums nos quatro packs que ele cobre). O manifest grava de onde veio
   o digest (`pack_sha256_source`), e divergência em qualquer das duas fontes é
   falha dura.

## Contexto otimizado por GPU

`max_model_len` não pode passar do `context_doc` da variante: um perfil que pede
400.000 num modelo de 262.144 é recusado na carga com `ConfigError`. Abaixo
disso, a janela não é mais fixa por perfil: `catalog.max_fitting_context()` faz
busca binária no maior múltiplo de 1024 tokens que cabe na GPU, usando a mesma
conta de `required_vram_gib` (pesos + visão + runtime + KV + drafter + folga).
O KV cresce com o contexto, então `_fits` é monotônico e a busca converge em
poucas iterações. O teto é `context_doc`, e o piso é 1024 tokens.

`catalog.compatible_variants()` calcula esse máximo para cada perfil de uma
variante e mantém o maior resultado. Empate prefere o perfil que já serve aquele
contexto e, depois, o registrado para a própria GPU. Variantes sem perfil
aparecem na tabela com a janela otimizada pelo runtime do catálogo, mas sem
receita de execução; a TUI não as oferece para seleção. A TUI copia o
`PerfilView` com a janela otimizada (`_visao_otimizada`) e grava esse valor em
`config.toml`; o CLI `byom models --gpu` usa a mesma função. O
`context_reason` do perfil continua sendo o motivo da receita fixa, não o da
janela calculada.

## Onde os números aparecem

A mesma conta alimenta `byom models`, a tela `Selecionar GPU` da TUI, o
`check_compatibility` do `config.toml` e o log de atualização. A tabela dos 39
perfis (GPU, contexto, KV, required, folga, margem, `fits`, origem do KV,
pipeline, drafter e engram) é regerada com `scripts/vram_table.py` e registrada
em [Update Log](/log.md); sondas de comportamento ficam em
`scripts/probe_revisao.py`. O TTS entra sem KV e com `Variant.overhead_gib`
para o pipeline talker + code2wav; ver [Qwen3-TTS Runtime](/qwen3-tts.md).

[^catalog-module]: `/src/byom/catalog.py`
[^worker]: `/worker/build_vllm_command.py` (`build_llama_args`, `build_strata_args`)
[^prepare]: `/worker/prepare_runtime.py` (`check_nvidia_driver`, `_prepare_strata`)
[^inkling-config]: https://huggingface.co/thinkingmachines/Inkling-2-Mini/raw/main/config.json (consultado em 2026-11-24)
[^strata-card]: https://huggingface.co/strata-engine/Inkling-2-Mini-Strata (revisão `5623ceb`, consultado em 2026-11-27)
[^strata-release]: https://github.com/Niko1221/Strata/releases/tag/v0.2.23 (consultado em 2026-11-27)
[^log-2026-11-24]: `/log.md` — entrada "KV por arquitetura (2026-11-24)"
[^turbo-card]: https://huggingface.co/AtomicChat/Qwen-Image-2.1-Turbo-GGUF (consultado em 2026-11-28)
[^turbo-uncensored]: [Qwen-Image-2.1 Turbo Uncensored](/qwen-image-turbo-uncensored.md)
[^qwen4-config]: https://huggingface.co/Qwen/Qwen4-35B-A3B/raw/main/config.json (consultado em 2026-12-07)
[^qwen4-unsloth]: https://unsloth.ai/docs/models/qwen4 (consultado em 2026-12-07)
[^qwen4-atomic]: https://huggingface.co/AtomicChat/Qwen4-35B-A3B-Uncensored-GGUF (consultado em 2026-12-07)
[^llama-b13054]: https://github.com/ggml-org/llama.cpp/releases/tag/b13054 (consultado em 2026-12-07)
[^chatrlabs]: https://huggingface.co/chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized (consultado em 2026-12-07)
