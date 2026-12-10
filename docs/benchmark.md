---
type: Runbook
title: Benchmark de decode pelo gateway
description: Medianas N=5, prompts congelados, timings separados, telemetria e gates de qualidade para comparar configurações sem trocar pesos ou KV.
tags: [benchmark, decode, colab, llama-cpp, strata]
status: stable
generated: { by: factory-droid, at: "2026-12-09" }
sources:
  - resource: /scripts/bench_decode.py
    title: Harness reproduzível da API OpenAI
  - resource: /tests/test_bench_decode.py
    title: Contratos de parsing, estatística e execução HTTP
---

# Benchmark de decode pelo gateway

O harness `scripts/bench_decode.py` mede o endpoint OpenAI do gateway. Não
aloca GPU, não troca perfis e não instala engines. Prepare o worker primeiro
conforme [Worker Runtime](/worker-runtime.md).

## Baseline

```bash
uv run python scripts/bench_decode.py \
  --base-url http://127.0.0.1:4000 --model inkling-2-mini \
  --experiment L0 --long-context 32768 \
  --output /tmp/L0.json --decisions /tmp/decisions.tsv
```

Os prompts são calibrados por `usage.prompt_tokens` perto de 512, 8192 e do
contexto longo escolhido. O JSON guarda o texto e a contagem real. Um warmup
por caso não entra na mediana; cinco execuções medidas entram.

O sampling é fixo: temperatura 1, top-p 1, top-k 0, min-p 0, esforço `high`.
As cinco seeds são 12345 a 12349. A comparação não deve mudar pesos, tipo de
KV, contexto servido ou sampling. Configure o mesmo ambiente para baseline
e candidato, intercalando repetições quando houver drift térmico ou de carga.

## Candidato

```bash
uv run python scripts/bench_decode.py \
  --base-url http://127.0.0.1:4000 --model inkling-2-mini \
  --experiment L1 --baseline /tmp/L0.json \
  --output /tmp/L1.json --decisions /tmp/decisions.tsv
```

O candidato reutiliza os prompts do baseline. Um fingerprint detecta mudança
de protocolo. O JSON preserva cada resposta, erro e métrica; o TSV guarda uma
linha por caso e experimento. Use caminhos fora do git para os resultados.
O script recusa sobrescrever um JSON existente ou anexar ao TSV com outro schema.

## Métricas

- **Decode:** `timings.predicted_per_second` quando presente.
- **Fallback de decode:** `(completion_tokens - 1) / (último conteúdo -
  primeiro conteúdo)`, identificado como `stream_estimate`. É uma estimativa
  de transporte, especialmente quando um chunk contém vários tokens. Não é
  contagem de chunks SSE. Não compare fontes diferentes.
- **Prefill:** somente `timings.prompt_per_second`. Ausente significa
  indisponível; TTFT não é usado como substituto.
- **TTFT e duração:** relógio monotônico do cliente, consumindo o SSE inteiro.
- **Aceitação do drafter:** total aceito dividido pelo total proposto nos
  campos `timings.draft_n_accepted` e `timings.draft_n`. Ausente não significa zero.
- **Faixa:** mínimo e máximo de decode ao lado da mediana. Sobreposição não
  recebe o rótulo de ganho confirmado.

Uma falha ou métrica de decode ausente invalida o caso. Erros não são
descartados para produzir uma mediana favorável. A ausência de telemetria
não invalida o decode, mas impede concluir que o orçamento de memória foi
verificado. O CLI retorna falha se um caso ou check de qualidade falhar.

## Telemetria na GPU

Execute na VM, apontando para o PID do runtime, não do gateway:

```bash
python scripts/bench_decode.py --telemetry-only --pid 1234
```

Para acompanhar uma medição feita na mesma VM:

```bash
python scripts/bench_decode.py \
  --base-url http://127.0.0.1:8001 --model inkling-2-mini \
  --experiment L0 --output /tmp/L0.json --decisions /tmp/decisions.tsv \
  --telemetry-command 'python scripts/bench_decode.py --telemetry-only --pid 1234'
```

O comando é argv, sem interpretação por shell, e deve emitir o snapshot JSON.
Também pode ser um comando SSH explicitamente fornecido. Não rode `nvidia-smi`
no cliente local para medir uma GPU remota.

VRAM é o máximo **amostrado** por `nvidia-smi`, não um pico absoluto
instrumentado. Major faults são a diferença do contador cumulativo em
`/proc/PID/stat` antes e depois da requisição. Falhas do monitor deixam
essas métricas indisponíveis.

## Gate de qualidade e limites

Cinco checks fixos: multiplicação, soma de frações, função Python `add`,
chamada de ferramenta para Tokyo e recuperação exata de chave em cerca de
16K tokens. O código do modelo é comparado por AST, nunca executado.

Baseline e candidato devem passar 5/5. Esses checks detectam regressões
específicas; não provam equivalência geral ou capacidade em tarefas complexas.
A preservação de qualidade também exige os mesmos pesos/KV e sampling
correto na [decodificação especulativa](/speculative-decoding.md).

Antes de declarar ganho, confirme o argv real, o trabalho executado, o
hardware real, a folga de VRAM, o gargalo em uma execução separada e o fluxo
ponta a ponta pelo proxy. Testes locais do harness não substituem medição
em GPU real.
