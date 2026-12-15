"""Catálogo estático e validado de GPUs do Colab e de modelos Unsloth.

Fonte única de números: este módulo. Nenhum outro arquivo do pacote deve
repetir valores de VRAM, memória de quantização, contexto, reasoning_effort
ou padrões de geração de imagem. Os valores de VRAM são de documentação
oficial do Google Cloud (Compute Engine), não de uma tabela publicada pelo
Colab; por isso `vram_approximate` é True.

`reasoning_effort` é uma propriedade do MODELO, não um padrão global: a página
de cada modelo determina o valor (ou não determina nenhum, como em Gemma 4).
`Variant.context` é o contexto SERVIDO pelo perfil; `Variant.context_doc` é o
máximo documentado pela página do modelo. A diferença é uma margem de memória
explicitamente registrada em `PROFILE_CONTEXTS`.
"""

from __future__ import annotations

import contextlib
import math
from dataclasses import dataclass, field

RUNTIMES = ("vllm", "llama-cpp", "image", "strata", "tts")

#: Runtimes sem KV cache autoregressivo: difusão de imagem e TTS. O contexto
#: deles é uma sentinela (1), não uma janela de chat.
NON_CHAT_RUNTIMES = frozenset({"image", "tts"})


def has_kv_cache(runtime: str) -> bool:
    """Difusão e TTS não têm KV por token; os demais runtimes têm."""
    return runtime not in NON_CHAT_RUNTIMES

GIB = 2**30

#: União dos valores documentados pelas páginas conferidas em 2026-11-23.
#: Inkling: blog HF + chat_template.jinja; Qwen3.8 e Muse: páginas Unsloth.
#: String livre (inclusive número) NÃO é aceita nesta fronteira.
REASONING_EFFORTS = ("off", "none", "minimal", "low", "medium", "high", "xhigh", "max")

DOCS_CHECKED_ON = "2026-11-23"

REASONING_SOURCE_INKLING = (
    "https://huggingface.co/blog/inkling2mini e "
    "https://huggingface.co/thinkingmachines/Inkling-2-Mini/blob/main/chat_template.jinja "
    "(2026-11-23): template default high (0.9); escala none/minimal/low/medium/"
    "high/xhigh/max; o uso de xhigh na avaliação veio do briefing e NÃO foi "
    "localizado como linha explícita nas páginas consultadas"
)
REASONING_SOURCE_QWEN38 = (
    "https://unsloth.ai/docs/models/qwen3.8.md (2026-11-23): "
    "'xhigh (default)' na lista de reasoning_effort e 'xhigh reasoning' nos benchmarks"
)
REASONING_SOURCE_QWEN4 = (
    "https://unsloth.ai/docs/models/qwen4 (2026-12-04) e "
    "https://huggingface.co/Qwen/Qwen4-35B-A3B/raw/main/README.md (2026-12-07): "
    "reasoning_effort default 'high' com níveis xhigh/high/low/off; o template "
    "aceita enable_thinking=false como equivalente a off"
)
REASONING_SOURCE_MUSE = (
    "https://unsloth.ai/docs/models/muse-glimmer.md (2026-11-23): "
    "'Thinking Settings' com low/medium/high/xhigh e tabela de benchmarks "
    "'Muse Glimmer-30B High Reasoning'"
)
REASONING_SOURCE_GEMMA = (
    "https://unsloth.ai/docs/models/gemma-4.md (2026-11-23): a página NÃO define "
    "reasoning_effort; define <|think|> no system prompt e enable_thinking"
)
REASONING_SOURCE_BONSAI = (
    "https://docs.prismml.com/models/bonsai-2-5-27b.md (2026-11-24): 'Reasoning "
    "efforts: xhigh (default) or medium' e, em Best practices, 'The model uses "
    "xhigh by default ... medium gives shorter responses ... low is not supported: "
    "when selected, the model behaves close to xhigh'"
)
GENERATION_SOURCE_IMAGE = (
    "https://unsloth.ai/docs/models/qwen-image-2.1.md (2026-11-23): "
    "'Defaults: 25 steps, guidance 1'. Equivalência com sd-server em "
    "https://github.com/leejet/stable-diffusion.cpp/blob/master/examples/server/api.md "
    "(2026-11-23): /v1/images/generations aceita sd_cpp_extra_args dentro de prompt; "
    "steps -> sample_params.sample_steps, guidance -> sample_params.guidance.txt_cfg. "
    "A mesma pagina sugere --steps 20 --cfg-scale 6.0 ao sd-cli; adotamos os "
    "defaults documentados da API Unsloth (25/1) conforme o briefing"
)

#: Sigmas fixas do schedule Turbo (8 passos). O último 0.0 encerra a amostragem;
#: o sd-server deriva o número de passos da CONTAGEM de `custom_sigmas`.
QWEN_IMAGE_TURBO_SIGMAS = [
    1.0,
    0.978453,
    0.95418,
    0.926626,
    0.89508,
    0.845148,
    0.704534,
    0.414568,
    0.0,
]

GENERATION_SOURCE_IMAGE_TURBO = (
    "https://huggingface.co/AtomicChat/Qwen-Image-2.1-Turbo-Uncensored-GGUF "
    "(2026-11-28): o card fixa 8 passos, CFG 1 e a lista exata de sigmas do "
    "schedule Turbo, e pede build c150a6b ou mais nova. Equivalência com "
    "sd-server na build fixada `master-982-0518b34-u27b9ddc` (2026-11-15, "
    "depois da correção c150a6b de 2026-10-06): "
    "https://github.com/leejet/stable-diffusion.cpp/blob/0518b34/docs/"
    "qwen_image_2.1.md documenta o preset `qwen-image-2.1-turbo` com "
    "`--sampling-method euler`, e "
    "https://github.com/leejet/stable-diffusion.cpp/blob/0518b34/examples/"
    "server/api.md documenta `sample_params.custom_sigmas` (o número de "
    "sigmas determina os passos) dentro de `sd_cpp_extra_args`"
)

GENERATION_SOURCE_IMAGE_OMNI = (
    "https://huggingface.co/chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized "
    "(2026-12-04): o card fixa 35 passos, CFG 5.0, sampler `er_sde` com "
    "`simple`, 768x1152 ou 1024x1024 e KV cache ligado; o modelo NÃO é "
    "destilado para poucos passos. Equivalência com sd-server em "
    "https://github.com/leejet/stable-diffusion.cpp/blob/master/examples/"
    "server/api.md (2026-12-07): /v1/images/generations aceita "
    "sd_cpp_extra_args dentro de prompt; steps -> sample_params.sample_steps, "
    "guidance -> sample_params.guidance.txt_cfg"
)

GENERATION_SOURCE_IMAGE_FLUX3 = (
    "https://github.com/leejet/stable-diffusion.cpp/blob/master/docs/models/flux3.md "
    "(2026-12-08): o Klein destilado usa 16 passos, CFG 1.0, sampler `euler` e a "
    "agenda padrão do BFL (time shift 6.93), sem lista de sigmas; "
    "https://huggingface.co/AtomicChat/FLUX-3-Image-Klein-GGUF (2026-12-08) repete "
    "os mesmos valores. O build fixado `master-982-0518b34` (2026-11-15) é "
    "posterior ao suporte day-0 a FLUX.3 (2026-10-16) e atende o mínimo "
    "`master-968-8cd731e`; o sd-server recebe os parâmetros via "
    "`sd_cpp_extra_args` (sample_steps, guidance.txt_cfg, sample_method)."
)

GENERATION_DEFAULT_FIELDS = frozenset({"steps", "guidance", "sample_method", "custom_sigmas"})
GENERATION_REQUIRED_DEFAULT_FIELDS = frozenset({"steps", "guidance"})

# Margens determinísticas (heurística de engenharia, não valor de documentação):
# 2 GiB para runtime/processo e 2 GiB por 32K de contexto em f16 (mínimo 1 GiB).
# O heurístico é o padrão de quem NÃO declarou `ModelEntry.kv_shape`: ele é
# conservador de propósito (superestima modelos com janela local), não uma
# medição. Modelo com `kv_shape` sai do heurístico (ver `KvProfile.cache_gib`).
RUNTIME_RESERVE_GIB = 2.0
KV_CACHE_GIB_PER_32K = 2.0
MIN_KV_CACHE_GIB = 1.0

#: Fator do KV por dtype. O número acima (2 GiB/32K) é f16; `fp8`/`int8` ocupam
#: metade (1 B/elem). `q8_0` no `llama.cpp` usa blocos GGML Q8_0 de 34 B para 32
#: elementos (1,0625 B/elem vs 2 B em f16 = fator 34/64 = 0,53125); `llama-server`
#: recebe `-ctk q8_0 -ctv q8_0` quando o perfil declara `kv_cache_dtype = "q8_0"`
#: (ex.: Qwen4 no build b13084+ com sparse FA decode para q8_0, PR #33682).
KV_CACHE_DTYPE_FACTORS = {
    "fp8": 0.5,
    "int8": 0.5,
    "q8_0": 34 / 64,
    "fp16": 1.0,
    "f16": 1.0,
}

#: dtypes de KV que o `llama-cpp` aceita declarar e emite como `-ctk`/`-ctv`.
LLAMA_KV_DTYPES = frozenset({"f16", "q8_0"})

#: dtype efetivo por runtime, usado na conta e nas mensagens.
#: `strata`: o engine `strata-inkling` 0.1.70 não aceita `--kv int8` (o `--help`
#: dele lista `auto|fp16|fp8|k8v8|k8v4` e ele recusa `int8` com "unknown --kv
#: value"), então o dtype de 8 bits vai no argv como `fp8` — mesmo 1 byte por
#: elemento do int8 do launcher, logo o mesmo fator 0,5.
KV_CACHE_RUNTIME_DEFAULT = {
    "vllm": "fp8",
    "llama-cpp": "f16",
    "image": "",
    "strata": "fp8",
}

#: Folga obrigatória entre o que o modelo ocupa e a VRAM utilizável da GPU.
#: HEURÍSTICA, não número de documentação: driver, contexto CUDA, alocadores e
#: fragmentação consomem memória mesmo com os pesos já residentes. 5% da VRAM
#: com piso de 1 GiB, e a checagem usa `<` — ficar EXATAMENTE no limite
#: (14,0 de pesos + runtime + KV + folga = 15,0 de 15,0) não aprova.
VRAM_HEADROOM_FRACTION = 0.05
VRAM_HEADROOM_MIN_GIB = 1.0

#: Custo do projetor de visão (mmproj) por MODELO, em GiB. Não é um valor
#: global: cada repo publica um projetor de tamanho próprio, e o padrão
#: `*mmproj*` do perfil resolve para o primeiro arquivo em ordem alfabética.
#: Bytes conferidos na API do HF em 2026-11-24:
#: Inkling `mmproj-F16.gguf` 639.348.160 B = 0,60 GiB (0,65 mantém a folga de
#: buffers que a nota original já cobria);
#: Gemma 26B `mmproj-BF16.gguf` 1.194.828.256 B = 1,11 GiB;
#: Gemma 31B `mmproj-BF16.gguf` 1.200.726.496 B = 1,12 GiB;
#: Muse `mmproj-Muse-Glimmer-30B-BF16.gguf` 3.849.173.728 B = 3,58 GiB (é o que
#: `*mmproj*` resolve: BF16 vem antes de Q8_0 e de kquant).
VISION_PROJECTOR_GIB = 0.65
VISION_PROJECTOR_GIB_BY_MODEL = {
    "inkling-2-mini": 0.65,
    "gemma-4-26b": 1.11,
    "gemma-4-31b": 1.12,
    "muse-glimmer-30b": 3.58,
}

#: Projetor do Qwen3-VL usado na edição de imagem (papel `vision`):
#: `mmproj-Qwen3VL-8B-Instruct-F16.gguf`, 1.159.029.824 B = 1,08 GiB (API do HF,
#: 2026-11-24). O `mmproj-Qwen-Image-2.1-Turbo-Uncensored-F16.gguf` do repo
#: AtomicChat tem 1.159.029.984 B = 1,08 GiB (2026-11-28): 160 B a mais, mesmo
#: valor arredondado, então a mesma constante cobre os dois.
IMAGE_VISION_GIB = 1.08

#: Projetor de visão do Bonsai 2.5: `Ternary-Bonsai-2.5-27B-mmproj-Q8_0.gguf`,
#: 629.246.976 B = 0,59 GiB (tree da API do HF, 2026-11-24). O repo publica
#: também o BF16 de 931.145.856 B = 0,87 GiB; o perfil usa o Q8_0 pelo nome
#: exato, então é ele que o orçamento cobra.
BONSAI_VISION_GIB = 0.59

#: Custo do drafter DSpark em VRAM quando o perfil declara `[worker] dspark`.
#: É o peso do próprio drafter, que o llama-server carrega ao lado do modelo
#: (`--model-draft`): `unsloth/Inkling-2-Mini-GGUF/dspark-Inkling-2-Mini-Q8_0.gguf`,
#: 503.889.952 B = 0,47 GiB (tree da API do HF, consultado em 2026-11-24). O
#: arquivo é baixado pelo `prepare_runtime` e vive no manifest como `drafter`.
DSPARK_DRAFTER_GIB = 0.47


def drafter_gib(worker: dict[str, object] | None) -> float:
    """VRAM extra do drafter, cobrada só quando existe ARQUIVO separado (`-md`).

    Um `spec` com `draft-mtp` carrega a cabeça de rascunho dentro do arquivo
    principal (`-m`) e não põe um segundo peso na GPU, então custa zero. O
    valor de 0,47 GiB é o do drafter DSpark do Inkling
    (`dspark-Inkling-2-Mini-Q8_0.gguf`, 503.889.952 B); outro arquivo de
    rascunho precisa de constante própria — a função não estima tamanho.
    """
    dados = worker or {}
    if dados.get("drafter_pattern"):
        return DSPARK_DRAFTER_GIB
    spec = dados.get("spec")
    if isinstance(spec, dict) and spec.get("drafter_pattern"):
        return DSPARK_DRAFTER_GIB
    return 0.0

GPU_SOURCE = (
    "Google Cloud, Compute Engine > GPU machine types > General comparison chart "
    "(docs.cloud.google.com/compute/docs/gpus), consultado em 2026-11-23"
)


@dataclass(frozen=True)
class Gpu:
    id: str
    label: str
    vram_gib: int
    bf16: bool
    colab_names: tuple[str, ...]
    vram_source: str
    vram_approximate: bool = True
    note: str = ""


@dataclass(frozen=True)
class ThinkingPolicy:
    """Transformação de prompt exigida pela página do Gemma 4 (2026-11-23).

    A chave explícita no catálogo — e não uma comparação do nome do modelo —
    é o que faz o gateway injetar o token e limpar o histórico.
    """

    system_token: str = "<|think|>"
    thought_open: str = "<|channel>thought"
    thought_close: str = "<channel|>"
    strip_history_thought: bool = True
    source: str = "https://unsloth.ai/docs/models/gemma-4.md (2026-11-23)"


@dataclass(frozen=True)
class Variant:
    id: str
    label: str
    memory_gib: float
    context: int  # contexto SERVIDO pelo perfil (usado no orçamento/localização)
    min_gpu: str
    context_doc: int = 0  # máximo documentado; 0 = não documentado nesta checagem
    available: bool = True
    reason: str = ""
    needs_custom_build: bool = False
    notes: tuple[str, ...] = ()
    context_reason: str = ""
    #: Custo do projetor de visão em GiB; > 0 apenas quando o perfil declara
    #: `mmproj_pattern` (o catálogo sozinho não carrega o projetor).
    vision_gib: float = 0.0
    #: Reserva fixa extra do runtime, em GiB, além de RUNTIME_RESERVE_GIB.
    #: Usada pelos pipelines multi-stage do TTS (talker + code2wav).
    overhead_gib: float = 0.0


@dataclass(frozen=True)
class KvProfile:
    """Forma do KV cache de um modelo híbrido: atenção completa + janela local.

    O heurístico `KV_CACHE_GIB_PER_32K` cobra o mesmo por token em TODAS as
    camadas e ignora a janela. Isso é conservador para um transformer denso e
    grosseiramente errado para um modelo de atenção híbrida: as camadas locais
    param de crescer em `window` tokens. Cada campo abaixo vem do `config.json`
    oficial do modelo (`source` + `checked_at`, no mesmo formato das outras
    fontes datadas do catálogo) — nada é inferido do nome do modelo.

    `window = 0` marca camada **linear** (atenção linear / recorrente): o estado
    é fixo, não existe KV por token e a camada não entra na conta que cresce com
    o contexto. É o caso das 48 camadas lineares do Qwen3.8-27B
    (`layer_types` com 3 `linear_attention` para cada `full_attention`).
    Janela positiva é sliding window: a camada paga `min(ctx, janela)`.

    `bytes_per_elem` é o dtype nativo do config (`torch_dtype`); o fator do
    `kv_cache_dtype` do runtime entra depois, em `cache_gib`.

    `indexer_rows`/`indexer_head_dim` cobrem o cache auxiliar do índice QSA do
    Qwen4, que cresce por token nas camadas de atenção completa. O llama.cpp
    guarda `indexer_rows` linhas de `indexer_head_dim` por célula (chave crua +
    chave agrupada do k-pool) numa cache MQA de 1 cabeça; `0` = sem índice.
    """

    layers_full: int
    layers_local: int
    kv_heads: int
    head_dim: int
    window: int
    bytes_per_elem: int = 2
    indexer_rows: int = 0
    indexer_head_dim: int = 0
    source: str = ""
    checked_at: str = ""

    @property
    def layers_total(self) -> int:
        return self.layers_full + self.layers_local

    def bytes_per_token(self, bytes_per_elem: float) -> float:
        """K + V de uma camada de atenção completa, em bytes por token."""
        return 2 * self.kv_heads * self.head_dim * bytes_per_elem

    def indexer_bytes_per_token(self, bytes_per_elem: float) -> float:
        """Cache do índice QSA de uma camada completa, em bytes por token."""
        return self.indexer_rows * self.indexer_head_dim * bytes_per_elem

    def cache_gib(self, max_model_len: int, dtype_factor: float = 1.0) -> float:
        """KV em GiB, arredondado PARA CIMA no centésimo.

        `(2 × kv_heads × head_dim × bytes_kv) × (full × ctx + local × min(ctx, janela))`
        somado ao cache auxiliar do índice QSA (`indexer_rows × indexer_head_dim ×
        bytes_nativo × full × ctx`), pois `-ctk/-ctv` no `llama.cpp` quantiza apenas
        K e V enquanto o índice QSA permanece em f16 (medido na L4: -556 MiB em 64K
        com `q8_0` contra ~600 MiB esperados só no K+V). Arredondar para cima garante
        que o orçamento nunca prometa memória a menos do que o runtime aloca.
        """
        bytes_per_elem = self.bytes_per_elem * dtype_factor
        elementos = self.layers_full * max_model_len + self.layers_local * min(
            max_model_len, self.window
        )
        bruto = (
            self.bytes_per_token(bytes_per_elem) * elementos
            + self.indexer_bytes_per_token(self.bytes_per_elem)
            * self.layers_full
            * max_model_len
        ) / GIB
        return math.ceil(bruto * 100) / 100


@dataclass(frozen=True)
class ModelEntry:
    id: str
    name: str
    runtime: str
    variants: tuple[Variant, ...]
    source: str
    #: Quem DESENVOLVE o modelo (equipe/empresa dona dos pesos originais).
    #: Não confundir com o publicador da quantização: esse é derivado em tempo
    #: de render da org do repositório de onde o byom baixa (`package_owner`).
    provider: str = ""
    notes: tuple[str, ...] = ()
    sampling: dict[str, float | int] = field(default_factory=dict)
    #: None = a página do modelo não documenta reasoning_effort.
    reasoning_effort: str | None = None
    reasoning_source: str = ""
    thinking: ThinkingPolicy | None = None
    generation_defaults: dict[str, int | float | str | list[float]] = field(default_factory=dict)
    generation_source: str = ""
    #: None = KV pelo heurístico `KV_CACHE_GIB_PER_32K` (não medido).
    #: Preenchido só com o `config.json` oficial em mãos.
    kv_shape: KvProfile | None = None


@dataclass(frozen=True)
class ProfileContext:
    """Contexto servido por UM perfil, com o motivo da redução documentada."""

    profile_id: str
    model_id: str
    variant_id: str
    context_doc: int
    context_served: int
    gpu_id: str
    reason: str
    kv_cache_dtype: str | None = None


GPUS: tuple[Gpu, ...] = (
    Gpu("T4", "Tesla T4", 15, False, ("T4",),
        GPU_SOURCE + "; VRAM utilizável de 15 GB no Colab (README e nota de "
        "qwen-image-2.1), não os 16 GiB do datasheet",
        note="Sem bf16; geração de imagem usa fp16. 15 GiB utilizáveis no Colab."),
    Gpu("L4", "L4", 24, True, ("L4",), GPU_SOURCE),
    Gpu("A100-40", "A100 40 GB", 40, True, ("A100",), GPU_SOURCE,
        note="No CLI do Colab, usar gpu=A100 com high_mem=false."),
    Gpu("A100-80", "A100 80 GB", 80, True, ("A100",), GPU_SOURCE,
        note="No CLI do Colab, usar gpu=A100 com high_mem=true."),
    Gpu("H100-80", "H100 80 GB", 80, True, ("H100",), GPU_SOURCE),
)

COLAB_GPU_SOURCE = (
    "FAQ oficial do Colab (research.google.com/colaboratory/faq.html, "
    "consultado em 2026-11-23): tipos de GPU variam com o tempo; a FAQ não "
    "publica uma tabela de VRAM."
)

INKLING_SOURCE = "https://unsloth.ai/docs/models/inkling-2-mini.md"
#: Card dos packs `.strata` do Inkling 2 Mini. O repositório NÃO publica GGUF nem
#: safetensors: publica packs no container do engine Strata (MIT). Por isso o
#: modelo entra pelo runtime `strata`, com binário fixado + pesos + argv montado.
STRATA_INKLING_SOURCE = "https://huggingface.co/strata-engine/Inkling-2-Mini-Strata"
#: Release do engine cujos componentes o perfil fixa (URL + sha256 de control e
#: engine). Publicada em 2026-11-27T18:43:32Z; os digests vieram da API do
#: GitHub e foram conferidos com `sha256sum` nos dois tarballs.
STRATA_ENGINE_SOURCE = "https://github.com/Niko1221/Strata/releases/tag/v0.2.23"
QWEN38_SOURCE = "https://unsloth.ai/docs/models/qwen3.8.md"
QWEN4_SOURCE = "https://unsloth.ai/docs/models/qwen4"
GEMMA4_SOURCE = "https://unsloth.ai/docs/models/gemma-4.md"
MUSE_SOURCE = "https://unsloth.ai/docs/models/muse-glimmer.md"
IMAGE_SOURCE = "https://unsloth.ai/docs/models/qwen-image-2.1.md"
FLUX3_SOURCE = (
    "https://huggingface.co/AtomicChat/FLUX-3-Image-Klein-GGUF "
    "(card e árvore de arquivos consultados em 2026-12-08)"
)
TTS_SOURCE = (
    "https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice "
    "(card e árvore de arquivos consultados em 2026-11-27)"
)
SDCPP_SOURCE = (
    "https://github.com/leejet/stable-diffusion.cpp/blob/master/docs/qwen_image_2.1.md"
)

#: Forma do KV do Inkling 2 Mini, lida no `config.json` oficial. `text_config`:
#: `num_hidden_layers` 24, `num_key_value_heads` 8, `head_dim` 128,
#: `local_layer_ids` com 20 entradas (0-4, 6-10, 12-16, 18-22) → 4 camadas de
#: atenção completa (5, 11, 17, 23) e 20 locais, `sliding_window_size` 1024,
#: `torch_dtype` bfloat16 → 2 bytes por elemento. Por token: 2 × 8 × 128 × 2 ×
#: 4 = 16 KiB; as locais somam 2 × 8 × 128 × 2 × 1024 × 20 = 80 MiB fixos.
INKLING_KV_SOURCE = "https://huggingface.co/thinkingmachines/Inkling-2-Mini/raw/main/config.json"


def inkling_kv_profile() -> KvProfile:
    """`ModelEntry.kv_shape` do Inkling 2 Mini (config.json, 2026-11-24)."""
    return KvProfile(
        layers_full=4,
        layers_local=20,
        kv_heads=8,
        head_dim=128,
        window=1024,
        bytes_per_elem=2,
        source=INKLING_KV_SOURCE,
        checked_at="2026-11-24",
    )


#: Forma do KV do Qwen3.8-27B — e de tudo que herda a arquitetura dele, como o
#: Bonsai 2.5. `text_config`: `num_hidden_layers` 64, `full_attention_interval`
#: 4 → 16 camadas de atenção completa (índices 3, 7, …, 63) e 48
#: `linear_attention`, `num_key_value_heads` 4, `head_dim` 256, `dtype`
#: bfloat16 → 2 B. As lineares têm estado recorrente fixo: `window = 0`, sem KV
#: por token. Por camada completa: 2 × 4 × 256 × 2 = 4 KiB por token; nas 16 =
#: **64 KiB por token**, exatamente o número dos docs do publicador
#: ("The FP16 KV cache costs 64 KiB per token on the 27B").
QWEN38_KV_SOURCE = "https://huggingface.co/Qwen/Qwen3.8-27B/raw/main/config.json"


def qwen38_kv_profile() -> KvProfile:
    """`ModelEntry.kv_shape` do Qwen3.8-27B / Bonsai 2.5 (config.json, 2026-11-24)."""
    return KvProfile(
        layers_full=16,
        layers_local=48,
        kv_heads=4,
        head_dim=256,
        window=0,
        bytes_per_elem=2,
        source=QWEN38_KV_SOURCE,
        checked_at="2026-11-24",
    )


#: Forma do KV do Qwen4-35B-A3B. `config.json`: 40 camadas com
#: `full_attention_interval` 4 → 10 de atenção completa e 30 lineares,
#: `num_key_value_heads` 2, `head_dim` 256, bfloat16 → 2 B. Por camada
#: completa: 2 × 2 × 256 × 2 = 2 KiB/token; nas 10 = **20 KiB/token**. O índice
#: QSA usa uma cache MQA de 1 cabeça × 128 dimensões em DUAS linhas por célula
#: (chave crua + chave agrupada do k-pool) nas 10 camadas completas: 2 × 128 ×
#: 2 = 512 B por camada, **5 KiB/token** no total. Soma: 25 KiB/token.
QWEN4_KV_SOURCE = (
    "https://huggingface.co/Qwen/Qwen4-35B-A3B/raw/main/config.json (2026-12-07): "
    "40 camadas, full_attention_interval=4, num_key_value_heads=2, head_dim=256, "
    "bfloat16; cache do índice QSA em "
    "https://github.com/ggml-org/llama.cpp/blob/b13054/src/llama-memory-hybrid-idx.cpp"
)


def qwen4_kv_profile() -> KvProfile:
    """`ModelEntry.kv_shape` do Qwen4-35B-A3B (config.json, 2026-12-07)."""
    return KvProfile(
        layers_full=10,
        layers_local=30,
        kv_heads=2,
        head_dim=256,
        window=0,
        bytes_per_elem=2,
        indexer_rows=2,
        indexer_head_dim=128,
        source=QWEN4_KV_SOURCE,
        checked_at="2026-12-07",
    )

#: Fonte de cada `ModelEntry.provider`: o card/repositório OFICIAL de quem
#: desenvolve o modelo, todos conferidos em 2026-11-24. Regra do repositório:
#: nome de empresa entra no catálogo só com fonte datada. Onde o card não cita
#: a empresa, o valor é o nome de exibição da org do Hugging Face.
PROVIDER_SOURCES: dict[str, str] = {
    "inkling-2-mini": (
        "https://huggingface.co/thinkingmachines/Inkling-2-Mini (2026-11-24): o card "
        "declara 'Model provider: Thinking Machines Lab, Inc.'"
    ),
    "inkling-2-mini-strata": (
        "https://huggingface.co/strata-engine/Inkling-2-Mini-Strata (2026-11-27): o card "
        "declara `license: apache-2.0` e `base_model: thinkingmachines/Inkling-2-Mini` e "
        "descreve o repo como 'builds of thinkingmachines/Inkling-2-Mini packed for Strata'; "
        "os pesos são da Thinking Machines Lab e o publicador do pack é `strata-engine`, "
        "derivado do repositório de onde o byom baixa"
    ),
    "qwen3.8-27b-awq": (
        "https://huggingface.co/Qwen (2026-11-24): 'the large language model family "
        "built by Alibaba Cloud'; https://huggingface.co/Qwen/Qwen3.8-27B é o repo oficial"
    ),
    "qwen3.8-27b-gguf": (
        "https://huggingface.co/Qwen (2026-11-24): família Qwen, 'built by Alibaba "
        "Cloud'; https://huggingface.co/Qwen/Qwen3.8-27B é o repo oficial"
    ),
    "qwen4-35b-a3b": (
        "https://huggingface.co/Qwen/Qwen4-35B-A3B (2026-12-07) é o repo oficial da "
        "família Qwen; https://huggingface.co/Qwen declara 'the large language model "
        "family built by Alibaba Cloud'. As variantes uncensored são GGUFs da "
        "AtomicChat (`ad-*`) e da SC117 (`sc117-*`, Apache-2.0 sobre Unsloth Dynamic)"
    ),
    "gemma-4": (
        "https://huggingface.co/google/gemma-4-31B-it (2026-11-24): 'built by Google "
        "DeepMind' no card"
    ),
    "muse-glimmer-30b": (
        "https://huggingface.co/meta-models/Muse-Glimmer-30B (2026-11-24): o card traz "
        "'Authors: Meta Superintelligence Lab'"
    ),
    "qwen-image-2.1": (
        "https://huggingface.co/Qwen/Qwen-Image-2.1 (2026-11-24) é o repo oficial da "
        "família Qwen, 'built by Alibaba Cloud' (card da org, mesma data)"
    ),
    "qwen-image-2.1-turbo-uncensored": (
        "https://huggingface.co/Qwen/Qwen-Image-2.1-Turbo (2026-11-28): checkpoint "
        "oficial da família Qwen, 'built by Alibaba Cloud'; o encoder abliterado e as "
        "quantizações são da AtomicChat"
    ),
    "qwen-image-2.1-omni-uncensored": (
        "https://huggingface.co/chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized "
        "(2026-12-04): repo oficial da ChatR Labs; o card declara base "
        "Qwen/Qwen-Image-2.1 e licença Qwen RESEARCH (não comercial)"
    ),
    "flux-3-image-klein": (
        "https://huggingface.co/black-forest-labs/flux-3-image-klein (2026-12-08): "
        "repo oficial da Black Forest Labs; o card da AtomicChat descreve o modelo "
        "como 'Black Forest Labs' 5.6B text-to-image and editing model' e declara "
        "`base_model: black-forest-labs/flux-3-image-klein`"
    ),
    "qwen3-tts": (
        "https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice (2026-11-27) é "
        "o repo oficial da família Qwen3-TTS; o card atribui o modelo ao time Qwen "
        "(Alibaba Cloud)"
    ),
    "minimax-m3.1-flash": (
        "https://huggingface.co/MiniMaxAI/MiniMax-M3.1-Flash (2026-11-24): repo oficial "
        "da org MiniMax"
    ),
    "glm-5.3-flash": (
        "https://huggingface.co/zai-org/GLM-5.3-Flash (2026-11-24): repo oficial; a org "
        "zai-org exibe 'Z.ai' e o card aponta a 'Z.ai API Platform'. 'Zhipu AI' NÃO foi "
        "localizado nas páginas consultadas — por isso o catálogo não usa esse nome"
    ),
    "deepseek-v4.1-flash": (
        "https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash (2026-11-24): repo "
        "oficial da org DeepSeek"
    ),
    "ternary-bonsai-2.5-27b": (
        "https://huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF (2026-11-24): o "
        "card NÃO declara uma frase de empresa — linka 'Prism ML Website' "
        "(prismml.com) e o whitepaper em PrismML-Eng/Bonsai-demo. O nome vem da org "
        "do HF (api/organizations/prism-ml → fullname 'Prism ML', mesma data) e do "
        "site dos docs (docs.prismml.com, navbar 'PrismML')"
    ),
}

#: Nomes de exibição das orgs de onde o byom BAIXA os pesos. Chave em minúsculas
#: (o HF não diferencia caixa na org); o valor é o que aparece na interface.
#: Org fora do mapa é exibida como escrita no repositório — derivar é o padrão,
#: embelezar é a exceção registrada aqui.
PACKAGE_OWNER_NAMES: dict[str, str] = {
    "unsloth": "Unsloth",
    "atomicchat": "AtomicChat",
    "qwen": "Qwen (Alibaba Cloud)",
    "chatrlabs": "ChatR Labs",
    "comfy-org": "Comfy-Org",
    "leejet": "leejet",
    "philbert440": "philbert440",
    "prism-ml": "Prism ML",
}


def package_owner(source: str) -> str:
    """Nome de exibição do dono do repositório de pesos (`org/repo[::pattern]`)."""
    spec = (source or "").strip()
    if not spec:
        return ""
    repo = spec.split("::", 1)[0]
    owner = repo.split("/", 1)[0].strip()
    if not owner:
        return ""
    return PACKAGE_OWNER_NAMES.get(owner.casefold(), owner)


def package_source(worker: dict[str, object] | None, model: str = "") -> str:
    """De onde o byom baixa os pesos: `model_repo`, o papel `diffusion` ou `model`.

    llama-cpp usa `[worker].model_repo`; imagem usa `[worker.image_roles].diffusion`
    (o repo do modelo de difusão, não VAE nem encoder de texto); vLLM aponta o
    checkpoint completo em `[config].model`. Recebe dicionários crus para não
    importar `config` aqui (ciclo de import).
    """
    dados = worker or {}
    repo = dados.get("model_repo")
    if isinstance(repo, str) and repo.strip():
        return repo.strip()
    roles = dados.get("image_roles")
    if isinstance(roles, dict):
        diffusion = roles.get("diffusion")
        if isinstance(diffusion, str) and diffusion.strip():
            return diffusion.strip()
    return (model or "").strip()

MODELS: tuple[ModelEntry, ...] = (
    ModelEntry(
        "inkling-2-mini", "Inkling 2 Mini", "llama-cpp",
        (
            Variant("q2", "UD-IQ2_XXS (2 bit)", 7.90, 32_768, "T4",
                    context_doc=1_000_000,
                    needs_custom_build=True,
                    context_reason="1M pediria 15,34 GiB de KV (só as 4 camadas completas "
                                   "crescem); 32K custa 0,58 e cabe nos 15 GiB da T4.",
                    notes=("`Mainline_Support/Inkling-2-Mini-UD-IQ2_XXS.gguf_file` tem "
                           "8.486.237.632 B = 7,90 GiB (não 10-11 GB); build loopado "
                           "obrigatório nos arquivos da raiz.",
                           "Com o KV medido pela arquitetura: 7,90 + 0,65 de visão + 2 de "
                           "runtime + 0,58 de KV em 32K = 11,13, mais 1,0 de folga = 12,13 "
                           "<= 15 GiB utilizáveis da T4. A GPU mínima é T4."),
                    vision_gib=VISION_PROJECTOR_GIB_BY_MODEL["inkling-2-mini"]),
            Variant("q4", "UD-Q4_K_XL (4 bit)", 18.0, 65_536, "L4",
                    context_doc=1_000_000,
                    needs_custom_build=True,
                    context_reason="18 GiB pesos + 0,65 visão + 2 runtime + 1,08 de KV em "
                                   "64K = 21,73: com a folga de 1,2 GiB dá 22,93 <= 24 GiB "
                                   "da L4. Em 128K (2,08 de KV) o total é 22,73 e passaria "
                                   "raspando (23,93 de 24): o perfil fica em 64K.",
                    notes=("17,6 GB recomendados; mmproj-F16.gguf adiciona 639 MB.",),
                    vision_gib=VISION_PROJECTOR_GIB_BY_MODEL["inkling-2-mini"]),
            Variant("q8", "UD-Q8_K_XL (8 bit)", 24.0, 131_072, "A100-40",
                    context_doc=1_000_000,
                    context_reason="24 GiB pesos + 0,65 visão + 2 runtime + 2,08 de KV em "
                                   "128K = 28,73: cabe na A100-40 com 11,27 GiB de margem; "
                                   "a L4 (24 GiB) não comporta os pesos.",
                    notes=("Faixa de 8 bit: 24 GB.",),
                    vision_gib=VISION_PROJECTOR_GIB_BY_MODEL["inkling-2-mini"]),
            # --- Publicador AtomicChat: mesmo modelo, receita AD por tensor ---
            # Bytes do tree do HF (AtomicChat/Inkling-2-Mini-GGUF, 2026-11-24),
            # convertidos para GiB dividindo por 2^30.
            Variant("ad-q6k", "AD-Q6_K (6 bit)", 22.15, 131_072, "A100-40",
                    context_doc=1_000_000,
                    context_reason="22,15 GiB pesos + 0,65 visão + 2 runtime + 2,08 de KV em "
                                   "128K = 26,88 GiB; a A100-40 fica com 13,12 de margem. "
                                   "Na L4 (24 GiB) nem em 32K: 25,38 + 1,2 de folga.",
                    notes=("AtomicChat/Inkling-2-Mini-GGUF (consultado em 2026-11-24): "
                           "`Inkling-2-Mini-AD-Q6_K.gguf` tem 23.787.472.864 B = 22,15 GiB.",
                           "Qualidade medida pelo publicador contra o próprio BF16: 97,6% "
                           "de top-1 e KLD média 0,0037 — qualidade de Q8_0 com 4 GB menos.",
                           "Requer llama.cpp b12600 ou mais novo, com o layout merged do PR "
                           "#32694 (o perfil fixa b12611) e `--jinja`."),
                    vision_gib=VISION_PROJECTOR_GIB_BY_MODEL["inkling-2-mini"]),
            Variant("ad-q4k", "AD-Q4_K (4 bit)", 15.39, 32_768, "L4",
                    context_doc=1_000_000,
                    context_reason="15,39 GiB pesos + 0,65 visão + 2 runtime + 0,58 de KV em "
                                   "32K = 18,62; na L4 (24 GiB) sobram 5,38 GiB, dos quais "
                                   "1,2 é a folga. Na T4 (15 GiB) não cabe.",
                    notes=("AtomicChat/Inkling-2-Mini-GGUF (consultado em 2026-11-24): "
                           "`Inkling-2-Mini-AD-Q4_K.gguf` tem 16.525.559.776 B = 15,39 GiB.",
                           "Quant recomendado pelo publicador: 96,3% de top-1 e KLD média "
                           "0,0080 — qualidade de Q5_K_M com 3,3 GB menos.",
                           "O exemplo de execução do publicador usa `-c 32768`, que é o "
                           "contexto servido aqui.",
                           "Requer llama.cpp b12600 ou mais novo, com o layout merged do PR "
                           "#32694 (o perfil fixa b12611) e `--jinja`."),
                    vision_gib=VISION_PROJECTOR_GIB_BY_MODEL["inkling-2-mini"]),
            Variant("ad-iq2xxs", "AD-IQ2_XXS (2 bit)", 9.71, 32_768, "T4",
                    context_doc=1_000_000,
                    context_reason="9,71 GiB pesos + 0,65 visão + 2 runtime + 0,58 de KV em "
                                   "32K = 12,94; com a folga de 1,0 GiB dá 13,94 <= 15 GiB "
                                   "da T4. O KV medido pela arquitetura é o que permite 32K "
                                   "(pelo heurístico de 2 GiB/32K seriam 15,36).",
                    notes=("AtomicChat/Inkling-2-Mini-GGUF (consultado em 2026-11-24): "
                           "`Inkling-2-Mini-AD-IQ2_XXS.gguf` tem 10.425.495.136 B = 9,71 GiB.",
                           "88,5% de top-1 e KLD média 0,084 no mesmo teste do publicador: "
                           "é o degrau para GPU pequena, com perda visível perto do BF16.",
                           "Requer llama.cpp b12600 ou mais novo, com o layout merged do PR "
                           "#32694 (o perfil fixa b12611) e `--jinja`."),
                    vision_gib=VISION_PROJECTOR_GIB_BY_MODEL["inkling-2-mini"]),
        ),
        INKLING_SOURCE,
        provider="Thinking Machines Lab",
        notes=(
            "26,4B MoE (5,4B ativos), visão, 1M de contexto.",
            "Atenção híbrida: 4 camadas completas + 20 com janela de 1024 tokens; o KV "
            "cresce só nas completas (0,58 GiB em 32K, 2,08 em 128K).",
            "Requer llama.cpp mainline b12611+ com os arquivos Mainline_Support; "
            "builds anteriores perdem os scales NVFP4 nas passadas 2 e 3 do loop.",
            "Sampling: temperature 1.0, top_p 1.0, top_k 0, min_p 0.",
        ),
        sampling={"temperature": 1.0, "top_p": 1.0, "top_k": 0, "min_p": 0.0},
        reasoning_effort="high",
        reasoning_source=REASONING_SOURCE_INKLING,
        kv_shape=inkling_kv_profile(),
    ),
    # --- Packs `.strata`: o mesmo modelo, num container que só o engine Strata
    # lê. O repo do HF não publica GGUF nem safetensors, então o byom precisa de
    # um runtime próprio (binário fixado + pesos baixados + argv montado), no
    # mesmo molde do sd-server. Bytes do tree da API do HF (`?blobs=true`,
    # revisão 5623ceb, consultado em 2026-11-27), divididos por 2^30.
    ModelEntry(
        "inkling-2-mini-strata", "Inkling 2 Mini (Strata, packs SQ)", "strata",
        (
            Variant("sq10", "SQ-10 (9,75 GiB, card de 12 GiB)", 9.75, 32_768, "T4",
                    context_doc=1_048_576,
                    context_reason="32K é o contexto servido: o KV em 8 bits custa 0,29 GiB "
                                   "(só as 4 camadas completas crescem, como no GGUF). O 1M "
                                   "documentado pediria 8,04 GiB só de KV e não caberia em "
                                   "card de Colab nenhum junto dos 9,75 GiB de pesos.",
                    notes=("HF `strata-engine/Inkling-2-Mini-Strata` (revisão 5623ceb, "
                           "consultado em 2026-11-27): `Inkling-2-Mini-SQ-10.strata` tem "
                           "10.471.526.400 B = 9,75 GiB, é o pack que o card recomenda para "
                           "card de 12 GiB e acerta o próximo token do modelo original em "
                           "92,35% dos casos (WikiText-2: 89,79%).",
                           "Pack fechado: o byom baixa o arquivo inteiro (sem download "
                           "seletivo de tensores) e o `prepare_runtime` confere o sha256 "
                           "contra o `SHA256SUMS.txt` do próprio repo.")),
            Variant("sq15", "SQ-15 (13,36 GiB, card de 16 GiB)", 13.36, 32_768, "L4",
                    context_doc=1_048_576,
                    context_reason="13,36 GiB de pesos + 2 de runtime + 0,29 de KV em 32K = "
                                   "15,65, mais 1,0 de folga = 16,65 > 15 GiB utilizáveis da "
                                   "T4: a GPU mínima é L4 (24 GiB), com 6,55 GiB de margem.",
                    notes=("HF `strata-engine/Inkling-2-Mini-Strata` (revisão 5623ceb, "
                           "consultado em 2026-11-27): `Inkling-2-Mini-SQ-15.strata` tem "
                           "14.348.316.672 B = 13,36 GiB; card de 16 GiB; 96,68% de acerto "
                           "de próximo token contra o original (WikiText-2: 95,97%).",)),
            Variant("sq20", "SQ-20 v2 (18,04 GiB, card de 24 GiB)", 18.04, 32_768, "L4",
                    context_doc=1_048_576,
                    context_reason="18,04 GiB de pesos + 2 de runtime + 0,29 de KV em 32K = "
                                   "20,33, mais 1,2 de folga = 21,53 <= 24 GiB da L4: cabe no "
                                   "card para o qual o pack foi feito, e com 2,47 GiB de "
                                   "margem extra na A100-40.",
                    notes=("HF `strata-engine/Inkling-2-Mini-Strata` (revisão 5623ceb, "
                           "consultado em 2026-11-27): `Inkling-2-Mini-SQv2-20.strata` tem "
                           "19.374.768.128 B = 18,04 GiB; layout `.strata` v1.1 "
                           "(16 KiB-aligned), mesmo trunk/experts do SQ-20 byte a byte e "
                           "drafter DSpark recalibrado; exige Strata 0.2.23+.",
                           "O `SHA256SUMS.txt` da mesma revisão (377 B) NÃO lista este "
                           "arquivo — ele cobre SQ-10, SQ-15, SQ-20 (o legado) e o pack de "
                           "visão. O sha256 conferido é o `lfs.oid` do tree do HF "
                           "(`429671f8eb5b50e593856e6eb82ebb7da9d1f07e99b553438b196f72cc86a6d6`), "
                           "que é o sha256 do conteúdo e bate com o `SHA256SUMS.txt` nos "
                           "quatro packs que ele lista.",
                           "O pack de visão (`Inkling-2-Mini-Vision.strata`, 636.526.592 B) "
                           "fica de fora desta integração: o engine 0.1.70 avisa em "
                           "`serve/inkling_kind.py` que 'does not read images yet'.")),
        ),
        STRATA_INKLING_SOURCE,
        provider="Thinking Machines Lab",
        notes=(
            "Packs `.strata` (container proprietário do engine Strata, "
            "github.com/Niko1221/Strata, MIT, C++/CUDA) que servem API compatível com "
            "a da OpenAI. O card declara Apache-2.0 nos pesos e "
            "`base_model: thinkingmachines/Inkling-2-Mini`; não há GGUF nem "
            "safetensors neste repositório.",
            "Engine `strata-inkling` 0.1.70 (release v0.2.23, publicada em "
            "2026-11-27T18:43:32Z): `engine-component.json` traz "
            "`min_driver.nvidia = \"575.51\"`, `backend: cuda`, `build_id "
            "ebda56cbaa19+cuda12.9` e `archs` sm_60..sm_120 (T4 = sm_75, A100 = sm_80/86, "
            "L4 = sm_89). Driver mais antigo que 575.51 faz o engine se recusar a subir.",
            "Arquitetura idêntica à do Inkling 2 Mini: looped transformer de 26,4B "
            "(3,4B ativos por token), 1M de contexto documentado, KV crescendo só nas 4 "
            "camadas completas — 0,29 GiB em 32K no KV de 8 bits e 0,58 em f16.",
            "Sem visão nesta versão (o engine só lê imagem com o shard "
            "`Inkling-2-Mini-Vision.strata` anexado, que este catálogo não baixa).",
            "Sampling: temperature 1.0, top_p 1.0, top_k 0, min_p 0 — o mesmo do card "
            "do modelo; o servidor do Strata aplica o template do pack e aceita "
            "`chat_template_kwargs.reasoning_effort`.",
        ),
        sampling={"temperature": 1.0, "top_p": 1.0, "top_k": 0, "min_p": 0.0},
        reasoning_effort="high",
        reasoning_source=REASONING_SOURCE_INKLING,
        kv_shape=inkling_kv_profile(),
    ),
    ModelEntry(
        "qwen3.8-27b-awq", "Qwen3.8 27B (AWQ, vLLM)", "vllm",
        (
            Variant("q4-awq", "W4A16-AWQ", 17.0, 262_144, "L4",
                    context_doc=262_144,
                    notes=("Faixa 4 bit da Unsloth: 16-19 GB; MTP pede 1-2 GB extras.",
                           "Dois perfis servem esta variante: 32K (A100-40) e 256K (A100-80).",)),
        ),
        QWEN38_SOURCE,
        provider="Qwen (Alibaba Cloud)",
        notes=("Checkpoint atual do repo: philbert440/Qwen3.8-27B-W4A16-AWQ.",),
        sampling={"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0},
        reasoning_effort="xhigh",
        reasoning_source=REASONING_SOURCE_QWEN38,
    ),
    ModelEntry(
        "qwen3.8-27b-gguf", "Qwen3.8 27B (GGUF)", "llama-cpp",
        (
            Variant("q3", "UD-Q3_K_XL (3 bit)", 12.0, 32_768, "L4",
                    context_doc=262_144,
                    context_reason="12 GiB pesos + 2 runtime + 2 KV = 16 GiB; a T4 tem 15 GiB "
                                   "utilizáveis, então a GPU mínima é L4."),
            Variant("q4", "UD-Q4_K_XL (4 bit)", 17.0, 32_768, "L4",
                    context_doc=262_144,
                    context_reason="17 GiB de pesos em L4: 2 GiB runtime + 2 GiB KV em 32K.",
                    notes=("Faixa 4 bit: 16-19 GB.",)),
        ),
        QWEN38_SOURCE,
        provider="Qwen (Alibaba Cloud)",
        notes=("Denso 27B, visão, raciocínio, 256K; sampling 1.0/0.95/20/0.0.",),
        sampling={"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0},
        reasoning_effort="xhigh",
        reasoning_source=REASONING_SOURCE_QWEN38,
    ),
    ModelEntry(
        "qwen4-35b-a3b", "Qwen4 35B-A3B", "llama-cpp",
        (
            Variant("iq4xs", "UD-IQ4_XS (4 bit)", 19.11, 32_768, "L4",
                    context_doc=1_048_576,
                    context_reason="19,11 GiB de pesos + 0,84 de visão + 2 de runtime + "
                                   "0,49 de KV q8_0 em 32K (15,625 KiB/token: K+V em q8_0 + "
                                   "índice QSA em f16) = 22,44, mais 1,2 de folga = 23,64 "
                                   "<= 24 GiB da L4; 64K (24,13) excede a folga.",
                    vision_gib=0.84,
                    notes=("Shard 1 de 20.516.282.464 B = 19,11 GiB; o shard 2 é o engram "
                           "`per_layer_token_embd.weight` de 11.520.258.240 B = 10,73 GiB "
                           "(residente em RAM na L4 com `--lazy-mode off`).",)),
            Variant("q3", "UD-Q3_K_XL (3 bit)", 18.03, 65_536, "L4",
                    context_doc=1_048_576,
                    context_reason="18,03 GiB de pesos + 0,84 de visão + 2 de runtime + "
                                   "0,98 de KV q8_0 em 64K = 21,85, mais 1,2 de folga = 23,05 "
                                   "<= 24 GiB da L4; 128K (24,03 e OOM medido em 23.034 MiB "
                                   "reais) não cabe com visão + MTP.",
                    vision_gib=0.84,
                    notes=("Shard 1 de 19.360.743.520 B = 18,03 GiB; engram de "
                           "11.520.258.240 B = 10,73 GiB no shard 2 (em RAM na L4).",)),
            Variant("q4", "UD-Q4_K_XL (4 bit)", 23.02, 524_288, "A100-40",
                    context_doc=1_048_576,
                    context_reason="23,02 GiB de pesos + 0,84 de visão + 2 de runtime + "
                                   "7,82 de KV q8_0 em 512K (b13084 PR #33682) = 33,68, mais "
                                   "2,0 de folga = 35,68 <= 40 GiB da A100-40; em f16 512K "
                                   "(40,36) não cabia.",
                    vision_gib=0.84,
                    notes=("Shard 1 de 24.719.106.144 B = 23,02 GiB; engram de "
                           "11.520.258.240 B = 10,73 GiB no shard 2 (em RAM na A100).",)),
            Variant("q6", "UD-Q6_K_XL (6 bit)", 28.36, 1_048_576, "A100-80",
                    context_doc=1_048_576,
                    context_reason="28,36 GiB de pesos + 0,84 de visão + 2 de runtime + "
                                   "15,63 de KV q8_0 em 1M = 46,83, mais 4,0 de folga = 50,83 "
                                   "<= 80 GiB da A100-80.",
                    vision_gib=0.84,
                    notes=("Shard 1 de 30.450.999.392 B = 28,36 GiB; o engram de "
                           "21.760.487.616 B = 20,27 GiB fica no shard 2 (em RAM na A100-80).",)),
            Variant("ad-iq2xxs", "AD-IQ2_XXS (2 bit, uncensored)", 10.82, 32_768, "T4",
                    context_doc=1_048_576,
                    context_reason="10,82 GiB de pesos (AD-IQ2_XXS shard 1, sem o engram de "
                                   "10,73 GiB e sem projetor de visão) + 2 de runtime + 0,49 de "
                                   "KV q8_0 em 32K = 13,31, mais 1,0 de folga = 14,31 < 15 GiB "
                                   "da T4.",
                    vision_gib=0.0,
                    notes=("Dois shards (AtomicChat 2026-12-08): shard 1 = 11.619.170.592 B "
                           "(10,82 GiB residentes); shard 2 PLE Q4_0 = 11.520.258.240 B "
                           "(10,73 GiB, mantido lazy no SSD na T4 de 12 GiB RAM). Text-only na "
                           "T4 (mmproj na GPU estoura 15 GiB). Top-1 76,79%, KL 0,4258, "
                           "0/20 EN.",)),
            Variant("ad-iq3s", "AD-IQ3_S (3 bit, uncensored)", 18.22, 65_536, "L4",
                    context_doc=1_048_576,
                    context_reason="18,22 GiB de pesos (AD-IQ3_S shard 1, sem o engram de "
                                   "10,73 GiB) + 0,84 de visão + 2 de runtime + 0,98 de KV q8_0 "
                                   "em 64K = 22,04, mais 1,2 = 23,24 <= 24 GiB da L4 (21.516 MiB "
                                   "medidos na L4 real de 23.034 MiB; 128K deu OOM em 22.502 MiB).",
                    vision_gib=0.84,
                    notes=("Dois shards (AtomicChat 2026-12-08): shard 1 = 19.568.091.424 B "
                           "(18,22 GiB residentes); shard 2 PLE Q4_0 = 11.520.258.240 B "
                           "(10,73 GiB, em RAM na L4 com `--lazy-mode off`). Top-1 86,55%, KL "
                           "0,1394 contra o BF16.",)),
            Variant("ad-iq4xs", "AD-IQ4_XS (4 bit, uncensored)", 21.08, 524_288, "A100-40",
                    context_doc=1_048_576,
                    context_reason="21,08 GiB de pesos (AD-IQ4_XS shard 1, sem o engram de "
                                   "11,92 GiB) + 0,84 de visão + 2 de runtime + 7,82 de KV q8_0 "
                                   "em 512K = 31,74, mais 2,0 = 33,74 <= 40 GiB da A100-40.",
                    vision_gib=0.84,
                    notes=("Dois shards (AtomicChat 2026-12-08): shard 1 = 22.629.933.344 B "
                           "(21,08 GiB residentes); shard 2 PLE = 12.800.286.912 B (11,92 GiB, "
                           "em RAM na A100). Top-1 88,03%, KL 0,1106 contra o BF16.",)),
            Variant("ad-q4km", "AD-Q4_K_M (4 bit, uncensored)", 22.81, 524_288, "A100-40",
                    context_doc=1_048_576,
                    context_reason="22,81 GiB de pesos (AD-Q4_K_M shard 1, sem o engram de "
                                   "13,11 GiB) + 0,84 de visão + 2 de runtime + 7,82 de KV q8_0 "
                                   "em 512K (b13084 PR #33682) = 33,47, mais 2,0 = 35,47 <= 40 GiB "
                                   "da A100-40.",
                    vision_gib=0.84,
                    notes=("Dois shards (AtomicChat 2026-12-08): shard 1 = 24.496.398.624 B "
                           "(22,81 GiB residentes); shard 2 PLE = 14.080.315.584 B (13,11 GiB, "
                           "em RAM na A100). Top-1 88,77%, KL 0,1048 contra o BF16.",)),
            Variant("ad-q6k", "AD-Q6_K (6 bit, uncensored)", 30.16, 1_048_576, "A100-80",
                    context_doc=1_048_576,
                    context_reason="30,16 GiB de pesos (AD-Q6_K shard 1, sem o engram de "
                                   "20,27 GiB) + 0,84 de visão + 2 de runtime + 15,63 de KV q8_0 "
                                   "em 1M = 48,63, mais 4,0 = 52,63 <= 80 GiB da A100-80.",
                    vision_gib=0.84,
                    notes=("Dois shards (AtomicChat 2026-12-08): shard 1 = 32.381.690.144 B "
                           "(30,16 GiB residentes); shard 2 PLE = 21.760.487.616 B (20,27 GiB, "
                           "em RAM na A100-80). Top-1 89,71%, KL 0,0950 contra o BF16.",)),
            Variant("sc117-q3", "UD-Q3_K_XL (3 bit, uncensored • SC117)", 18.03, 65_536, "L4",
                    context_doc=1_048_576,
                    context_reason="18,03 GiB de pesos (SC117 UD-Q3_K_XL, sem o engram de "
                                   "10,73 GiB no shard 2) + 0,84 de visão + 2 de runtime + "
                                   "0,98 de KV q8_0 em 64K = 21,85, mais 1,2 = 23,05 <= 24 GiB "
                                   "da L4 (21.562 MiB medidos na L4 real de 23.034 MiB).",
                    vision_gib=0.84,
                    notes=("`SC117/Qwen4-35B-A3B-abliterated-UD-GGUF` (Apache-2.0): transplante "
                           "direto sobre Unsloth Dynamic v3.1 com cabeça MTP sincronizada ao "
                           "fix oficial de 2026-12-07 (`e45bb952`). Shard 1: 19.360.743.520 B "
                           "= 18,03 GiB; shard 2 PLE: 11.520.258.240 B = 10,73 GiB (em RAM na "
                           "L4). Medido na L4 (b13084 + KV q8_0 + MTP n_max=3 prob): 95,0 t/s "
                           "em 512, 82,5 em 8K, 83,5 em 42K, 70,3 em thinking (temp=1.0).",)),
            Variant("sc117-q4", "UD-Q4_K_XL (4 bit, uncensored • SC117)", 23.02, 524_288, "A100-40",
                    context_doc=1_048_576,
                    context_reason="23,02 GiB de pesos (SC117 UD-Q4_K_XL, sem o engram de "
                                   "10,73 GiB no shard 2) + 0,84 de visão + 2 de runtime + "
                                   "7,82 de KV q8_0 em 512K (b13084 PR #33682) = 33,68, mais 2,0 "
                                   "= 35,68 <= 40 GiB da A100-40; em A100-80 atinge 1M.",
                    vision_gib=0.84,
                    notes=("`SC117/Qwen4-35B-A3B-abliterated-UD-GGUF`: shard 1 de "
                           "24.719.106.144 B = 23,02 GiB; shard 2 PLE de 10,73 GiB (em RAM). "
                           "Cabeça MTP oficial de 2026-12-07 (`e45bb952`): aceitação MTP "
                           "15-20 pp maior que AtomicChat em teste pareado na L4.",)),
            Variant(
                "sc117-q6", "UD-Q6_K_XL (6 bit, uncensored • SC117)", 28.36, 1_048_576, "A100-80",
                context_doc=1_048_576,
                context_reason=(
                    "28,36 GiB de pesos (SC117 UD-Q6_K_XL, sem o engram de "
                    "20,27 GiB no shard 2) + 0,84 de visão + 2 de runtime + "
                    "15,63 de KV q8_0 em 1M = 46,83, mais 4,0 = 50,83 <= 80 GiB da "
                    "A100-80."
                ),
                vision_gib=0.84,
                notes=("`SC117/Qwen4-35B-A3B-abliterated-UD-GGUF`: shard 1 de "
                       "30.450.999.392 B = 28,36 GiB; shard 2 PLE de 21.760.487.616 B = "
                       "20,27 GiB (em RAM na A100-80). MTP sincronizado (`e45bb952`) + "
                       "KLD ~0,04.",)),
        ),
        QWEN4_SOURCE,
        provider="Qwen (Alibaba Cloud)",
        notes=(
            "MoE multimodal de 35B totais/3B ativos, com 20B de n-gram embeddings "
            "(engram), 2B de MTP e contexto nativo de 1.048.576 tokens "
            "(`config.json`, 2026-12-07); Apache-2.0.",
            "Todos os GGUFs (Unsloth, SC117 e AtomicChat desde o split de 2026-12-08) "
            "separam o engram `per_layer_token_embd.weight` no shard 2 (10,73–20,27 GiB) "
            "e usam `-ot per_layer_token_embd=CPU`, cobrando na VRAM apenas o shard 1. "
            "Na T4 (12 GiB RAM) o engram fica `--lazy-mode on` no SSD; na L4 (52 GiB "
            "RAM) e A100 (83–167 GiB RAM) usa `--lazy-mode off` residente em RAM (0 page "
            "faults, +18,9% em thinking, 0 MiB extra de VRAM).",
            "MTP e tuning no Colab (medido em T4 e L4 em 2026-12-08/09): build pinado "
            "`b13084` (inclui PR #33682 sparse FA decode para `-ctk q8_0 -ctv q8_0`: "
            "+20,2% em 42K sobre b13054+q8_0, -744 MiB pico de VRAM na L4 e 512K na "
            "A100-40). `--spec-type draft-mtp --spec-draft-sampling probabilistic` com "
            "`n_max=3` em SC117/Unsloth (MTP oficial `e45bb952`, medido 95,0/82,5/83,5 "
            "t/s na L4) e `n_max=2` em AtomicChat AD (71,6/66,5/67,3 t/s na L4), mais "
            "`-fa on`, `--parallel 1`, `-b 4096 -ub 1024` (+10–22% prefill) e `--cache-ram 0`.",
            "Sampling de thinking (default): 1.0/0.95/20/0.0; non-thinking: "
            "0.7/0.80/20/0.0 + `presence_penalty` 1.5. `reasoning_effort` default "
            "`high`; níveis xhigh/high/low/off (`enable_thinking=false` = off).",
            "Variantes uncensored: `ad-*` (AtomicChat, 2 shards) e `sc117-*` (SC117 sobre "
            "Unsloth Dynamic v3.1, cabeça MTP oficial `e45bb952` e KLD ~0,04 — "
            "+24–33% mais rápido em decode na L4 real que AD-IQ3_S com mesma VRAM).",
            "Visão: `mmproj-BF16.gguf` (0,84 GiB) em L4/A100; `ad-iq2xxs` na T4 é text-only.",
        ),
        sampling={"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0},
        reasoning_effort="high",
        reasoning_source=REASONING_SOURCE_QWEN4,
        kv_shape=qwen4_kv_profile(),
    ),
    ModelEntry(
        "ternary-bonsai-2.5-27b", "Ternary Bonsai 2.5 27B", "llama-cpp",
        (
            Variant("q2", "Q2_0 • upstream", 7.15, 32_768, "T4",
                    context_doc=262_144,
                    context_reason="7,15 GiB de pesos + 0,59 de visão + 2 de runtime "
                                   "+ 2,00 de KV em 32K (64 KiB/token pelas 16 camadas "
                                   "de atenção completa) = 11,74, mais 1,0 de folga = "
                                   "12,74 <= 15 GiB utilizáveis da T4. 64K ainda passaria "
                                   "na regra (14,74), com 0,26 GiB de sobra além da folga; "
                                   "o perfil fica em 32K.",
                    vision_gib=BONSAI_VISION_GIB,
                    notes=("`Ternary-Bonsai-2.5-27B-Q2_0.gguf` tem 7.673.194.848 B = "
                           "7,15 GiB (tree da API do HF, 2026-11-24); roda no llama.cpp "
                           "upstream. Build anterior ao piso carrega o arquivo e gera "
                           "lixo em silêncio.",)),
            Variant("ptq1", "PTQ1_0 • fork", 5.58, 65_536, "T4",
                    context_doc=262_144,
                    context_reason="5,58 GiB de pesos + 0,59 de visão + 2 de runtime + "
                                   "4,00 de KV em 64K = 12,17, mais 1,0 de folga = 13,17 "
                                   "<= 15 GiB da T4.",
                    vision_gib=BONSAI_VISION_GIB,
                    notes=("`Ternary-Bonsai-2.5-27B-PTQ1_0.gguf` tem 5.993.834.848 B = "
                           "5,58 GiB; é o arquivo que o card chama de 5,93 GB. Exige o "
                           "binário do fork PrismML (kernels ternary), não o upstream.",)),
            Variant("ptq1-mtp", "PTQ1_0-MTP • fork", 5.80, 65_536, "T4",
                    context_doc=262_144,
                    context_reason="5,80 GiB de pesos (cabeça MTP embutida, sem drafter "
                                   "separado) + 0,59 de visão + 2 de runtime + 4,00 de KV "
                                   "em 64K = 12,39, mais 1,0 de folga = 13,39 <= 15 GiB da T4.",
                    vision_gib=BONSAI_VISION_GIB,
                    notes=("`Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf` tem 6.232.818.944 B "
                           "= 5,80 GiB; a cabeça MTP vem DENTRO do arquivo, carregado "
                           "como `-m` (não `-md`). Ganho medido pelo publicador: 1,5-1,8× "
                           "de decode em NVIDIA.",)),
        ),
        "https://docs.prismml.com/models/bonsai-2-5-27b.md",
        provider="Prism ML",
        notes=(
            "Ternary 1,76 bit/peso, 27,36B parâmetros (0,47B de visão), Apache-2.0; "
            "base Qwen/Qwen3.8-27B (híbrida: 64 camadas, ~75% linear, 262.144 máx.). O "
            "card declara 5,93 GB contra 53,8 GB do FP16.",
            "`Q2_0` roda no llama.cpp upstream; o piso é **b11556** no card "
            "(`prism-ml/Ternary-Bonsai-2.5-27B-GGUF`) e nas três páginas de docs "
            "conferidas (`/run/llamacpp`, `/download/formats`, `/models/bonsai-2-5-27b`) "
            "em 2026-11-24 — nenhuma delas publica `b11555`. Builds mais velhos carregam "
            "o `Q2_0` e geram lixo sem avisar.",
            "`PTQ1_0` e o MTP exigem o binário do **fork PrismML** (upstream recusa o "
            "tipo como desconhecido; o PR de upstream está aberto). Binário fixado: "
            "`prism-b12128-d7b2896`, o build onde o preset MTP foi medido.",
            "Sampling de thinking (card \"Best Practices\" + docs): temperature 1.0, "
            "top_p 0.95, top_k 20, min_p 0.0, sem presence/repeat penalty — presença "
            "1.0/1.5 e repeat são dos modelos pequenos da família. `min_p = 0.0` é o "
            "valor do card E dos docs, com `--min-p` passado explícito porque o default "
            "do llama.cpp é 0.05 (o `--help` da build fixada confirma: "
            "`--min-p N ... (default: 0.05, 0.0 = disabled)`).",
            "Raciocínio: `xhigh` é o default e `medium` é suportado; `low` NÃO é "
            "suportado — quando selecionado o modelo se comporta como `xhigh`. Para "
            "limitar o raciocínio, o caminho é orçamento de tokens, não esforço menor.",
            "O irmão `prism-ml/Ternary-Bonsai-2.5-27B-mlx-2bit` (`library_name: mlx`, "
            "Apple Silicon) não tem perfil: o byom roda no Colab (CUDA) e não tem "
            "runtime MLX.",
        ),
        sampling={"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0},
        reasoning_effort="xhigh",
        reasoning_source=REASONING_SOURCE_BONSAI,
        kv_shape=qwen38_kv_profile(),
    ),
    ModelEntry(
        "gemma-4", "Gemma 4", "llama-cpp",
        (
            Variant("e2b-q4", "E2B 4 bit", 4.0, 131_072, "L4", context_doc=131_072,
                    context_reason="4 GiB pesos + 2 runtime + 8 KV = 14,0; com 1,0 de "
                                   "folga dá 15,0, exatamente o limite da T4 — que a "
                                   "checagem estrita reprova. A L4 atende 131K."),
            Variant("e4b-q4", "E4B 4 bit", 6.0, 65_536, "T4",
                    context_doc=131_072,
                    context_reason="6 GiB de pesos em T4: 65.536 tokens mantêm 4 GiB de KV."),
            Variant("12b-q4", "12B UD-Q4_K_XL", 8.0, 32_768, "T4",
                    context_doc=262_144,
                    context_reason="8 GiB de pesos em T4: 32K mantêm 2 GiB de KV."),
            Variant("26b-a4b-q4", "26B-A4B UD-Q4_K_XL", 18.0, 32_768, "A100-40",
                    context_doc=262_144,
                    context_reason="18 GiB pesos + 1,11 visão + 2 runtime + 2 KV = 23,11, "
                                   "mais 1,2 de folga = 24,31: não cabe em L4 (24 GiB). A "
                                   "A100-40 tem 15,69 GiB de margem em 32K.",
                    vision_gib=VISION_PROJECTOR_GIB_BY_MODEL["gemma-4-26b"]),
            Variant("31b-q4", "31B UD-Q4_K_XL", 20.0, 131_072, "A100-40",
                    context_doc=262_144,
                    context_reason="20 GiB pesos + 1,12 visão + 2 runtime + 8 KV = 31,12 na "
                                   "A100-40, com 6,88 GiB de margem.",
                    vision_gib=VISION_PROJECTOR_GIB_BY_MODEL["gemma-4-31b"]),
        ),
        GEMMA4_SOURCE,
        provider="Google DeepMind",
        notes=(
            "Sampling: temperature 1.0, top_p 0.95, top_k 64.",
            "Thinking: token <|think|> no início do system prompt; em mult turno, "
            "manter só a resposta final visível no histórico.",
        ),
        sampling={"temperature": 1.0, "top_p": 0.95, "top_k": 64, "min_p": 0.0},
        # A página NÃO documenta reasoning_effort para Gemma 4. Não inventar valor.
        reasoning_effort=None,
        reasoning_source=REASONING_SOURCE_GEMMA,
        thinking=ThinkingPolicy(),
    ),
    ModelEntry(
        "muse-glimmer-30b", "Muse Glimmer 30B", "llama-cpp",
        (
            Variant("q2", "UD-Q2_K_XL (2 bit)", 12.0, 32_768, "L4",
                    context_doc=131_072,
                    needs_custom_build=True,
                    context_reason="12 GiB pesos + 3,58 visão + 2 runtime + 2 KV = 19,58: "
                                   "a T4 (15 GiB utilizáveis) não comporta.",
                    vision_gib=VISION_PROJECTOR_GIB_BY_MODEL["muse-glimmer-30b"]),
            Variant("q4", "UD-Q4_K_XL (4 bit)", 17.0, 65_536, "A100-40",
                    context_doc=131_072,
                    needs_custom_build=True,
                    context_reason="17 GiB pesos + 3,58 visão + 2 runtime + 4 KV = 26,58: "
                                   "L4 (24 GiB) não comporta; a A100-40 fica com 11,42 GiB.",
                    vision_gib=VISION_PROJECTOR_GIB_BY_MODEL["muse-glimmer-30b"]),
            Variant("q6", "UD-Q6_K_XL (6 bit)", 22.0, 131_072, "A100-40",
                    context_doc=131_072, needs_custom_build=True),
        ),
        MUSE_SOURCE,
        provider="Meta Superintelligence Lab",
        notes=(
            "Denso 30B com visão; 131.072 de contexto padrão, até 262.144.",
            "Exige llama.cpp com suporte a Muse Glimmer fixado em b12649; "
            "confirmar suporte na primeira execução real.",
            "Sampling: temperature 1.0, top_p 0.95, top_k 64; raciocínio "
            "low/medium/high/xhigh.",
        ),
        sampling={"temperature": 1.0, "top_p": 0.95, "top_k": 64, "min_p": 0.0},
        reasoning_effort="high",
        reasoning_source=REASONING_SOURCE_MUSE,
    ),
    ModelEntry(
        "qwen-image-2.1", "Qwen-Image-2.1", "image",
        (
            Variant("fp8-int8", "FP8 repo / INT8-ConvRot", 12.07, 0, "L4",
                    notes=("GPU com 24 GB ou mais; 7,26 GB de pesos INT8-ConvRot.",
                           "Soma dos bytes publicados (2026-11-24): 7.256.783.064 "
                           "(diffusion_models/qwen_image_2.1_int8_convrot) + "
                           "5.027.784.800 (Qwen3VL-8B-Instruct-Q4_K_M) + "
                           "675.509.688 (vae bf16) = 12.960.077.552 B = 12,07 GiB.",
                           "12,07 GiB + 2 de runtime + 1 de folga = 15,07 > 15 GiB "
                           "utilizáveis da T4; a GPU mínima segue L4 (24 GiB).",
                           "Projetor de visão para edição: mmproj-Qwen3VL-8B-Instruct-F16.gguf "
                           "(1.159.029.824 B = 1,08 GiB), carregado por --llm_vision."),
                    vision_gib=IMAGE_VISION_GIB),
            Variant("q4km", "GGUF Q4_K", 9.22, 0, "T4",
                    notes=("Pesos + encoder + VAE somam, nos bytes publicados "
                           "(2026-11-24), 4.197.494.816 (qwen_image_2.1-Q4_K, 4,20 GB) + "
                           "5.027.784.800 (Qwen3VL-8B-Instruct-Q4_K_M) + 675.509.688 "
                           "(vae bf16) = 9.900.789.304 B = 9,22 GiB.",
                           "O repositório publica Q4_K, não Q4_K_M: o perfil usa o nome "
                           "exato do arquivo.",
                           "9,22 GiB + 2 de runtime + 1,0 de folga = 12,22 <= 15 GiB "
                           "utilizáveis: cabe na T4, que é a GPU mais barata.",
                           "Com o projetor de visão da edição (1,08 GiB): 9,22 + 1,08 + 2 + "
                           "1,0 = 13,30 <= 15 GiB, ainda cabe na T4."),
                    vision_gib=IMAGE_VISION_GIB),
        ),
        IMAGE_SOURCE,
        provider="Qwen (Alibaba Cloud)",
        notes=(
            "Modelo de difusão (7B de imagem + Qwen3-VL 8B), servido por sd-server "
            "em POST /v1/images/generations — NÃO é /v1/chat/completions.",
            "T4 Colab de 15 GB: 1024x1024 em ~120 s (25 passos, fp16); treino exige bf16.",
        ),
        generation_defaults={"steps": 25, "guidance": 1.0},
        generation_source=GENERATION_SOURCE_IMAGE,
    ),
    ModelEntry(
        "qwen-image-2.1-turbo-uncensored", "Qwen-Image-2.1 Turbo Uncensored", "image",
        (
            Variant("q4k", "AD-Q4_K • encoder + denoiser", 9.47, 0, "T4",
                    notes=("AtomicChat (consultado em 2026-11-28): "
                           "`Qwen-Image-2.1-Turbo-AD-Q4_K.gguf` tem 4.201.694.944 B = "
                           "3,91 GiB; `Qwen-Image-2.1-Turbo-Uncensored-AD-Q4_K.gguf` "
                           "tem 5.287.517.120 B = 4,92 GiB; o VAE compartilhado tem "
                           "675.509.688 B = 0,63 GiB.",
                           "Soma dos três: 10.164.721.752 B = 9,47 GiB; + 1,08 de "
                           "visão + 2 de runtime + 1,0 de folga = 13,55 <= 15 GiB "
                           "utilizáveis da T4."),
                    vision_gib=IMAGE_VISION_GIB),
            Variant("q8", "Q8_0 • encoder + denoiser", 15.81, 0, "L4",
                    notes=("AtomicChat (consultado em 2026-11-28): "
                           "`Qwen-Image-2.1-Turbo-Q8_0.gguf` tem 7.591.577.312 B = "
                           "7,07 GiB; `Qwen-Image-2.1-Turbo-Uncensored-Q8_0.gguf` tem "
                           "8.709.520.096 B = 8,11 GiB; o VAE compartilhado tem "
                           "675.509.688 B = 0,63 GiB.",
                           "Soma dos três: 16.976.607.096 B = 15,81 GiB; + 1,08 de "
                           "visão + 2 de runtime + 1,2 de folga = 20,09 <= 24 GiB da "
                           "L4; a T4 (15 GiB utilizáveis) não comporta."),
                    vision_gib=IMAGE_VISION_GIB),
        ),
        "https://huggingface.co/AtomicChat/Qwen-Image-2.1-Turbo-Uncensored-GGUF",
        provider="Qwen (Alibaba Cloud)",
        notes=(
            "Encoder abliterado: a direção de recusa é projetada fora (Apache-2.0) e "
            "o denoiser Turbo fica inalterado; o checkpoint oficial é da Qwen e as "
            "quantizações AD são da AtomicChat.",
            "Schedule Turbo fixo: 8 passos, CFG 1,0, `euler` e as 9 sigmas do card; o "
            "gateway injeta os quatro em `sample_params` (sample_steps, "
            "guidance.txt_cfg, sample_method e custom_sigmas).",
            "O encoder de texto é um Qwen3-VL GGUF comum; o mmproj F16 do repo "
            "uncensored é o projetor de visão usado só em /v1/images/edits.",
        ),
        generation_defaults={
            "steps": 8,
            "guidance": 1.0,
            "sample_method": "euler",
            "custom_sigmas": list(QWEN_IMAGE_TURBO_SIGMAS),
        },
        generation_source=GENERATION_SOURCE_IMAGE_TURBO,
    ),
    ModelEntry(
        "qwen-image-2.1-omni-uncensored", "Qwen-Image-2.1 Omni Uncensored", "image",
        (
            Variant("q4km", "GGUF Q4_K_M", 9.48, 0, "T4",
                    notes=("ChatR Labs (consultado em 2026-12-07): "
                           "`qwen-image-2.1-step90000-Q4_K_M.gguf` tem "
                           "4.474.346.272 B = 4,17 GiB; o encoder Qwen3-VL 8B "
                           "`Qwen3VL-8B-Instruct-Q4_K_M.gguf` tem 5.027.784.800 B = "
                           "4,68 GiB; o VAE bf16 tem 675.509.688 B = 0,63 GiB.",
                           "Soma dos três: 10.177.640.760 B = 9,48 GiB; + 1,08 de "
                           "visão + 2 de runtime + 1,0 de folga = 13,56 <= 15 GiB "
                           "utilizáveis da T4."),
                    vision_gib=IMAGE_VISION_GIB),
            Variant("q8", "GGUF Q8_0", 12.47, 0, "L4",
                    notes=("ChatR Labs (consultado em 2026-12-07): "
                           "`qwen-image-2.1-step90000-Q8_0.gguf` tem "
                           "7.687.183.136 B = 7,16 GiB; o encoder Qwen3-VL 8B "
                           "`Qwen3VL-8B-Instruct-Q4_K_M.gguf` tem 5.027.784.800 B = "
                           "4,68 GiB; o VAE bf16 tem 675.509.688 B = 0,63 GiB.",
                           "Soma dos três: 13.390.477.624 B = 12,47 GiB; + 1,08 de "
                           "visão + 2 de runtime + 1,2 de folga = 16,75 <= 24 GiB da "
                           "L4; a T4 (15 GiB utilizáveis) não comporta."),
                    vision_gib=IMAGE_VISION_GIB),
        ),
        "https://huggingface.co/chatrlabs/Qwen-Image-2.1-Uncensored-Omni-Quantized",
        provider="ChatR Labs",
        notes=(
            "Modelo de difusão (Qwen-Image-2.1 + adaptador Omni rank-128 em LoRA "
            "1.0), vendido só como pesos quantizados; o encoder de texto, o "
            "processador e o VAE vêm do Qwen/Qwen-Image-2.1.",
            "GGUF: Q4_0 4.197.522.208, Q4_K_M 4.474.346.272, Q5_K_M "
            "5.212.543.776, Q6_K 5.996.878.624, Q8_0 7.687.183.136 e BF16 "
            "14.230.297.376 B (tree do HF, 2026-12-04). O catálogo serve Q4_K_M na "
            "T4 e Q8_0 na L4; os outros ficam documentados sem perfil.",
            "Schedule padrão: 35 passos, CFG 5.0, sampler `er_sde`/`simple` "
            "(ComfyUI), 768x1152 ou 1024x1024, KV cache ligado. As LoRAs Turbo de "
            "8/4 passos são arquivos separados (a de 4 passos tem 671.148.320 B) e "
            "NÃO entram no orçamento padrão.",
            "Licença: Qwen RESEARCH LICENSE AGREEMENT (não comercial); o card "
            "declara `license: other`, `license_name: qwen-research`. Uso "
            "comercial exige licença separada do Qwen.",
            "O projeto Omni e as quantizações são da ChatR Labs; a base "
            "Qwen-Image-2.1 é da Qwen/Alibaba Cloud.",
        ),
        generation_defaults={"steps": 35, "guidance": 5.0},
        generation_source=GENERATION_SOURCE_IMAGE_OMNI,
    ),
    ModelEntry(
        "flux-3-image-klein", "FLUX.3 Image Klein", "image",
        (
            Variant("q5k", "AD-Q5_K + encoder Q8_0", 8.43, 0, "T4",
                    notes=("AtomicChat (consultado em 2026-12-08): "
                           "`FLUX-3-Image-Klein-AD-Q5_K.gguf` tem 4.436.515.808 B = "
                           "4,13 GiB; o encoder uncensored "
                           "`Qwen3-VL-4B-Instruct-Uncensored-Q8_0.gguf` tem "
                           "4.280.406.288 B = 3,99 GiB; o VAE `vae/ae.safetensors` "
                           "tem 336.211.292 B = 0,31 GiB.",
                           "Soma dos três: 9.053.133.388 B = 8,43 GiB; + 2 de "
                           "runtime + 1,0 de folga = 11,43 <= 15 GiB utilizáveis "
                           "da T4.",
                           "Não há projetor de visão separado: o pipeline do "
                           "FLUX.3 usa as imagens de referência da edição sem "
                           "`--llm_vision`.",
                           "Não medido no Colab.")),
            Variant("bf16", "BF16 + encoder BF16", 18.15, 0, "L4",
                    notes=("AtomicChat (consultado em 2026-12-08): "
                           "`FLUX-3-Image-Klein-BF16.gguf` tem 11.097.398.240 B = "
                           "10,33 GiB; o encoder "
                           "`Qwen3-VL-4B-Instruct-Uncensored-BF16.gguf` tem "
                           "8.051.286.688 B = 7,50 GiB; o VAE tem 0,31 GiB.",
                           "Soma dos três: 19.484.896.220 B = 18,15 GiB; + 2 de "
                           "runtime + 1,2 de folga = 21,35 <= 24 GiB da L4; a T4 "
                           "(15 GiB utilizáveis) não comporta.",
                           "Não medido no Colab.")),
        ),
        FLUX3_SOURCE,
        provider="Black Forest Labs",
        notes=(
            "Modelo de difusão de 5,6B (geração e edição) servido pelo sd-server "
            "em POST /v1/images/generations — NÃO é /v1/chat/completions.",
            "Klein é destilado para 16 passos e CFG 1.0 com sampler `euler`; a "
            "agenda padrão do BFL (time shift 6.93) não precisa de lista de sigmas. "
            "O gateway injeta os três valores em `sd_cpp_extra_args`.",
            "Encoder de texto: Qwen3-VL-4B-Instruct uncensored da AtomicChat "
            "(FLUX-3-Image-Klein-TE-Uncensored-GGUF); os perfis usam a variante "
            "Q8_0 ou BF16, e o VAE `vae/ae.safetensors` vem do repo do modelo de "
            "difusão.",
            "Licença FLUX Kommunity: os pesos e o VAE permitem uso não comercial; "
            "o card da AtomicChat registra uso comercial dos outputs para "
            "Qualifying Users com receita anual abaixo de US$ 5 milhões. O "
            "encoder de texto é Apache-2.0.",
            "O repo publica Q8_0, AD-Q5_K, AD-Q4_K e BF16; o catálogo serve "
            "Q5_K na T4 e BF16 na L4. O upsampler de prompt (Qwen3.5 9B) é um "
            "modelo separado, não usado pelo sd-server; ele ficaria no runtime "
            "`llama-cpp`, não neste.",
            "Edição com imagens de referência existe no sd.cpp (`-r`, até 10), "
            "mas o gateway ainda exige o papel `vision` para /v1/images/edits; "
            "os perfis FLUX.3 não declaram `--llm_vision`, então a edição "
            "responde 501. A geração não é afetada.",
        ),
        generation_defaults={"steps": 16, "guidance": 1.0, "sample_method": "euler"},
        generation_source=GENERATION_SOURCE_IMAGE_FLUX3,
    ),
    ModelEntry(
        "qwen3-tts", "Qwen3-TTS", "tts",
        (
            Variant(
                "0.6b-customvoice", "0.6B CustomVoice", 2.32, 1, "T4",
                notes=(
                    "Pesos somados pela API do HF (2026-01-29): model.safetensors "
                    "1.811.626.576 B + speech_tokenizer/model.safetensors "
                    "682.293.092 B = 2.493.919.668 B = 2,32 GiB.",
                    "Pipeline vLLM-Omni (talker + code2wav); reserva de 6 GiB além "
                    "dos 2 GiB de runtime.",
                    "Não medido no Colab. A deploy config de 0.3 por stage foi "
                    "validada pela receita em uma RTX 4090 de 24 GiB.",
                ),
                overhead_gib=6.0,
            ),
            Variant(
                "1.7b-customvoice", "1.7B CustomVoice", 4.21, 1, "L4",
                notes=(
                    "Pesos somados pela API do HF (2026-01-29): model.safetensors "
                    "3.833.402.552 B + speech_tokenizer/model.safetensors "
                    "682.293.092 B = 4.515.695.644 B = 4,21 GiB.",
                    "Pipeline vLLM-Omni (talker + code2wav); reserva de 9 GiB além "
                    "dos 2 GiB de runtime. A receita só publica medição em MI300X; "
                    "a L4 é o mínimo conservador.",
                    "Não medido no Colab.",
                ),
                overhead_gib=9.0,
            ),
        ),
        TTS_SOURCE,
        provider="Qwen (Alibaba Cloud)",
        notes=(
            "TTS, não chat: POST /v1/audio/speech e GET /v1/audio/voices.",
            "Servido por vLLM-Omni (`vllm serve <model> --omni --deploy-config ...`); "
            "um checkpoint por vez e sem /v1/chat/completions.",
            "CustomVoice traz 9 timbres embutidos. VoiceDesign e Base (clonagem) "
            "usam o mesmo runtime e ficam para variantes futuras.",
            "A receita oficial pede vLLM/vLLM-Omni >= 0.20; o perfil pina 0.34.0.",
        ),
    ),
    ModelEntry(
        "minimax-m3.1-flash", "MiniMax-M3.1-Flash", "llama-cpp",
        (
            Variant("q4", "UD-Q4_K_XL (4 bit)", 256.0, 16_384, "H100-80",
                    available=False,
                    reason="Não cabe em GPU única do Colab: 249,4 GB de download; "
                           "orçamento de 256 GB+ (RAM+VRAM) para 4 bit."),
        ),
        "https://unsloth.ai/docs/models/minimax-m3.1-flash.md",
        provider="MiniMax",
        notes=("1 bit 129,4 GB; 2 bit 143,9 GB; orçamento 160 GB+ em 2 bit.",),
    ),
    ModelEntry(
        "glm-5.3-flash", "GLM-5.3-Flash", "llama-cpp",
        (
            Variant("q3", "UD-Q3_K_XL (3 bit)", 147.54, 32_768, "H100-80",
                    available=False,
                    reason="Não cabe em GPU única do Colab: 147,54 GB de download em "
                           "3 bit; docs recomendam dispositivo de 128 GB."),
        ),
        "https://unsloth.ai/docs/models/glm-5.3-flash.md",
        provider="Z.ai",
        notes=("1 bit 93,09 GB; 3 bit UD-IQ3_XXS 120,37 GB; 4 bit 199,71 GB.",),
    ),
    ModelEntry(
        "deepseek-v4.1-flash", "DeepSeek-V4.1-Flash", "llama-cpp",
        (
            Variant("q4", "UD-Q4_K_XL (4 bit)", 500.7, 1_048_576, "H100-80",
                    available=False,
                    reason="Não cabe em GPU única do Colab: 500,7 GB de download em "
                           "4 bit; tabela das docs indica 305 GB + Engram em SSD."),
        ),
        "https://unsloth.ai/docs/models/deepseek-v4.1-flash.md",
        provider="DeepSeek",
        notes=("1 bit 128-145 GB; Q8_K_XL 508,4 GB; requer 128 GB+ de RAM.",),
    ),
)

#: Contexto REAL de cada perfil. `Variant.context` é o valor de referência da
#: variante; aqui a redução fica explícita por perfil/GPU, com o motivo.
PROFILE_CONTEXTS: tuple[ProfileContext, ...] = (
    ProfileContext("qwen3.8-27b-32k", "qwen3.8-27b-awq", "q4-awq", 262_144, 32_768,
                   "A100-40", "A100 40 GB sem high_mem: 32K limita o KV a 2 GiB."),
    ProfileContext("qwen3.8-27b-256k", "qwen3.8-27b-awq", "q4-awq", 262_144, 262_144,
                   "A100-80", "Contexto máximo documentado mantido em A100 80 GB (high_mem)."),
    ProfileContext("inkling-2-mini-iq2-gguf", "inkling-2-mini", "q2", 1_000_000, 32_768,
                   "T4", "7,90 GiB de pesos + 0,65 visão + 2 runtime + 0,58 de KV em 32K "
                         "(medido pela arquitetura) = 11,13, mais 1,0 de folga = 12,13 <= "
                         "15 GiB utilizáveis da T4."),
    ProfileContext("inkling-2-mini-q4-gguf", "inkling-2-mini", "q4", 1_000_000, 65_536,
                   "L4", "18 GiB pesos + 0,65 visão + 2 runtime + 1,08 de KV em 64K = "
                         "21,73, mais 1,2 de folga = 22,93 <= 24 GiB da L4: a A100-40 "
                         "deixou de ser necessária."),
    ProfileContext("inkling-2-mini-q8-gguf", "inkling-2-mini", "q8", 1_000_000, 131_072,
                   "A100-40", "24 GiB pesos + 0,65 visão + 2 runtime + 2,08 de KV em 128K "
                              "= 28,73 na A100-40, com 11,27 GiB de margem; a L4 não "
                              "comporta os pesos."),
    ProfileContext("inkling-2-mini-ad-q6k", "inkling-2-mini", "ad-q6k", 1_000_000, 131_072,
                   "A100-40", "22,15 GiB pesos + 0,65 visão + 2 runtime + 2,08 de KV em "
                              "128K = 26,88, mais 2,0 de folga = 28,88 <= 40 GiB da "
                              "A100-40. A L4 não comporta nem em 32K (25,38 + 1,2)."),
    ProfileContext("inkling-2-mini-ad-q6k-dspark", "inkling-2-mini", "ad-q6k", 1_000_000,
                   131_072, "A100-40",
                   "Mesmos 26,88 GiB do AD-Q6_K em 128K mais o drafter DSpark de 0,47 "
                   "GiB = 27,35, mais 2,0 de folga = 29,35 <= 40 GiB da A100-40. O "
                   "drafter é um segundo arquivo (`--model-draft`), então entra na "
                   "conta; a cabeça MTP do Bonsai não entraria."),
    ProfileContext("inkling-2-mini-ad-q4k", "inkling-2-mini", "ad-q4k", 1_000_000, 32_768,
                   "L4", "15,39 GiB pesos + 0,65 visão + 2 runtime + 0,58 de KV em 32K = "
                         "18,62, mais 1,2 de folga = 19,82 <= 24 GiB da L4 (5,38 de sobra). "
                         "32K é o contexto do exemplo de execução do publicador "
                         "(`-c 32768`)."),
    ProfileContext("inkling-2-mini-ad-iq2xxs", "inkling-2-mini", "ad-iq2xxs", 1_000_000,
                   32_768, "T4",
                   "9,71 GiB pesos + 0,65 visão + 2 runtime + 0,58 de KV em 32K = 12,94, "
                   "mais 1,0 de folga = 13,94 <= 15 GiB da T4. O KV medido pela arquitetura "
                   "(4 camadas completas, 20 com janela de 1024) é o que torna 32K "
                   "possível: pelo heurístico seriam 15,36 e o perfil ficaria em 16K."),
    ProfileContext("inkling-2-mini-strata-sq10", "inkling-2-mini-strata", "sq10", 1_048_576,
                   32_768, "T4",
                   "9,75 GiB de pesos + 2 de runtime + 0,29 de KV em 32K no KV de 8 bits "
                   "(o engine do Strata só cresce nas 4 camadas completas) = 12,04, mais "
                   "1,0 de folga = 13,04 <= 15 GiB utilizáveis da T4."),
    ProfileContext("inkling-2-mini-strata-sq15", "inkling-2-mini-strata", "sq15", 1_048_576,
                   32_768, "L4",
                   "13,36 GiB de pesos + 2 de runtime + 0,29 de KV em 32K = 15,65, mais "
                   "1,2 de folga = 16,85 <= 24 GiB da L4; a T4 (15 GiB utilizáveis) não "
                   "comporta nem os pesos sozinhos."),
    ProfileContext("inkling-2-mini-strata-sq20", "inkling-2-mini-strata", "sq20", 1_048_576,
                   32_768, "L4",
                   "18,04 GiB de pesos (pack SQ-20 v2, layout v1.1) + 2 de runtime + 0,29 "
                   "de KV em 32K = 20,33, mais 1,2 de folga = 21,53 <= 24 GiB da L4, o card "
                   "para o qual o pack foi feito; na A100-40 sobram 18,47 GiB."),
    ProfileContext("qwen3.8-27b-q3-gguf", "qwen3.8-27b-gguf", "q3", 262_144, 32_768,
                   "L4", "12 GiB pesos + 2 runtime + 2 KV = 16 GiB: não cabe nos 15 GiB "
                         "utilizáveis da T4."),
    ProfileContext("qwen3.8-27b-q4-gguf", "qwen3.8-27b-gguf", "q4", 262_144, 32_768,
                   "L4", "17 GiB de pesos em L4: 32K mantém 2 GiB de KV."),
    ProfileContext("gemma-4-e4b-q4-gguf", "gemma-4", "e4b-q4", 131_072, 65_536,
                   "T4", "6 GiB de pesos em T4: 65.536 tokens mantêm 4 GiB de KV."),
    ProfileContext("gemma-4-12b-q4-gguf", "gemma-4", "12b-q4", 262_144, 32_768,
                   "T4", "8 GiB de pesos em T4: 32K mantêm 2 GiB de KV."),
    ProfileContext("gemma-4-26b-a4b-q4-gguf", "gemma-4", "26b-a4b-q4", 262_144, 32_768,
                   "A100-40", "18 GiB pesos + 1,11 visão + 2 runtime + 2 KV = 23,11, mais "
                              "1,2 de folga = 24,31 > 24 GiB da L4; a A100-40 comporta 32K "
                              "com 15,69 GiB de margem."),
    ProfileContext("gemma-4-31b-q4-gguf", "gemma-4", "31b-q4", 262_144, 131_072,
                   "A100-40", "20 GiB pesos + 0,65 visão + 2 runtime + 8 KV = 30,65 na "
                              "A100-40, com 2 GiB de margem."),
    ProfileContext("muse-glimmer-30b-q2-gguf", "muse-glimmer-30b", "q2", 131_072, 32_768,
                   "L4", "12 GiB pesos + 0,65 visão + 2 runtime + 2 KV = 16,65: a T4 de "
                         "15 GiB utilizáveis não comporta."),
    ProfileContext("muse-glimmer-30b-q4-gguf", "muse-glimmer-30b", "q4", 131_072, 65_536,
                   "A100-40", "17 GiB pesos + 0,65 visão + 2 runtime + 4 KV = 23,65: não "
                              "cabe em L4 com a folga de 1,2 GiB."),
    ProfileContext("qwen-image-2.1-q4km", "qwen-image-2.1", "q4km", 0, 1,
                   "T4", "Modelo de difusão não tem janela autoregressiva; 1 é sentinela. "
                         "9,22 GiB de pesos + 2 de runtime + 1,0 de folga = 12,22 <= 15 GiB "
                         "utilizáveis da T4, então a GPU barata serve."),
    ProfileContext("qwen-image-2.1-fp8", "qwen-image-2.1", "fp8-int8", 0, 1,
                   "L4", "Modelo de difusão não tem janela autoregressiva; 1 é sentinela. "
                         "12,07 GiB de pesos + 2 de runtime + 1,0 de folga = 15,07 > 15 GiB "
                         "da T4; a L4 (24 GiB) comporta."),
    ProfileContext("qwen-image-2.1-turbo-uncensored-q4k", "qwen-image-2.1-turbo-uncensored",
                   "q4k", 0, 1, "T4",
                   "9,47 GiB de pesos (AD-Q4_K do encoder 4,92 + AD-Q4_K do denoiser "
                   "3,91 + VAE 0,63) + 1,08 de visão + 2 de runtime = 12,55, mais 1,0 de "
                   "folga = 13,55 <= 15 GiB utilizáveis da T4."),
    ProfileContext("qwen-image-2.1-turbo-uncensored-q8", "qwen-image-2.1-turbo-uncensored",
                   "q8", 0, 1, "L4",
                   "15,81 GiB de pesos (Q8_0 do encoder 8,11 + Q8_0 do denoiser 7,07 + "
                   "VAE 0,63) + 1,08 de visão + 2 de runtime = 18,89, mais 1,2 de folga = "
                   "20,09 <= 24 GiB da L4; a T4 (15 GiB utilizáveis) não comporta."),
    ProfileContext("qwen-image-2.1-omni-uncensored-q4km", "qwen-image-2.1-omni-uncensored",
                   "q4km", 0, 1, "T4",
                   "9,48 GiB de pesos (Q4_K_M do denoiser 4,17 + encoder Qwen3-VL 8B "
                   "4,68 + VAE 0,63) + 1,08 de visão + 2 de runtime = 12,56, mais 1,0 "
                   "de folga = 13,56 <= 15 GiB utilizáveis da T4."),
    ProfileContext("qwen-image-2.1-omni-uncensored-q8", "qwen-image-2.1-omni-uncensored",
                   "q8", 0, 1, "L4",
                   "12,47 GiB de pesos (Q8_0 do denoiser 7,16 + encoder Qwen3-VL 8B "
                   "4,68 + VAE 0,63) + 1,08 de visão + 2 de runtime = 15,55, mais 1,2 "
                   "de folga = 16,75 <= 24 GiB da L4; a T4 não comporta."),
    ProfileContext("flux-3-image-klein-q5k", "flux-3-image-klein", "q5k", 0, 1, "T4",
                   "Modelo de difusão não tem janela autoregressiva; 1 é sentinela. "
                   "8,43 GiB de pesos (AD-Q5_K 4,13 + encoder Q8_0 3,99 + VAE 0,31) "
                   "+ 2 de runtime = 10,43, mais 1,0 de folga = 11,43 <= 15 GiB "
                   "utilizáveis da T4."),
    ProfileContext("flux-3-image-klein-bf16", "flux-3-image-klein", "bf16", 0, 1, "L4",
                   "Modelo de difusão não tem janela autoregressiva; 1 é sentinela. "
                   "18,15 GiB de pesos (BF16 10,33 + encoder BF16 7,50 + VAE 0,31) "
                   "+ 2 de runtime = 20,15, mais 1,2 de folga = 21,35 <= 24 GiB da "
                   "L4; a T4 (15 GiB utilizáveis) não comporta."),
    ProfileContext("qwen3-tts-0.6b-customvoice", "qwen3-tts", "0.6b-customvoice", 0, 1,
                   "T4", "TTS não tem janela de chat; 1 é sentinela. 2,32 GiB de pesos + "
                         "2 de runtime + 6 de pipeline = 10,32, mais 1,0 de folga = 11,32 "
                         "<= 15 GiB da T4."),
    ProfileContext("qwen3-tts-1.7b-customvoice", "qwen3-tts", "1.7b-customvoice", 0, 1,
                   "L4", "TTS não tem janela de chat; 1 é sentinela. 4,21 GiB de pesos + "
                         "2 de runtime + 9 de pipeline = 15,21, mais 1,2 de folga = 16,41 "
                         "<= 24 GiB da L4."),
    ProfileContext("ternary-bonsai-25-27b-q2", "ternary-bonsai-2.5-27b", "q2", 262_144,
                   32_768, "T4",
                   "7,15 GiB de pesos + 0,59 de visão + 2 de runtime + 2,00 de KV em 32K "
                   "= 11,74, mais 1,0 de folga = 12,74 <= 15 GiB utilizáveis da T4. O KV "
                   "vem da arquitetura do Qwen3.8-27B: 64 KiB/token só nas 16 camadas de "
                   "atenção completa, as 48 lineares têm estado fixo."),
    ProfileContext("ternary-bonsai-25-27b-ptq1", "ternary-bonsai-2.5-27b", "ptq1",
                   262_144, 65_536, "T4",
                   "5,58 GiB de pesos + 0,59 de visão + 2 de runtime + 4,00 de KV em 64K "
                   "= 12,17, mais 1,0 de folga = 13,17 <= 15 GiB da T4."),
    ProfileContext("ternary-bonsai-25-27b-ptq1-mtp", "ternary-bonsai-2.5-27b", "ptq1-mtp",
                   262_144, 65_536, "T4",
                   "5,80 GiB de pesos (a cabeça MTP vem dentro do arquivo, então NÃO há "
                   "drafter separado na conta) + 0,59 de visão + 2 de runtime + 4,00 de KV "
                   "em 64K = 12,39, mais 1,0 de folga = 13,39 <= 15 GiB da T4."),
    ProfileContext("qwen4-35b-a3b-iq4xs", "qwen4-35b-a3b", "iq4xs", 1_048_576, 32_768, "L4",
                   "19,11 GiB de pesos + 0,84 de visão + 2 de runtime + 0,49 de KV q8_0 em "
                   "32K = 22,44, mais 1,2 de folga = 23,64 <= 24 GiB da L4; 64K excede a folga.",
                   kv_cache_dtype="q8_0"),
    ProfileContext("qwen4-35b-a3b-q3", "qwen4-35b-a3b", "q3", 1_048_576, 65_536, "L4",
                   "18,03 GiB de pesos + 0,84 de visão + 2 de runtime + 0,98 de KV q8_0 em "
                   "64K = 21,85, mais 1,2 de folga = 23,05 <= 24 GiB da L4; 128K não cabe.",
                   kv_cache_dtype="q8_0"),
    ProfileContext("qwen4-35b-a3b-q4", "qwen4-35b-a3b", "q4", 1_048_576, 524_288, "A100-40",
                   "23,02 GiB de pesos + 0,84 de visão + 2 de runtime + 7,82 de KV q8_0 em "
                   "512K (b13084 PR #33682) = 33,68, mais 2,0 de folga = 35,68 <= 40 GiB da "
                   "A100-40.",
                   kv_cache_dtype="q8_0"),
    ProfileContext("qwen4-35b-a3b-q6", "qwen4-35b-a3b", "q6", 1_048_576, 1_048_576, "A100-80",
                   "28,36 GiB de pesos + 0,84 de visão + 2 de runtime + 15,63 de KV q8_0 em "
                   "1M = 46,83, mais 4,0 de folga = 50,83 <= 80 GiB da A100-80.",
                   kv_cache_dtype="q8_0"),
    ProfileContext("qwen4-35b-a3b-ad-iq2xxs", "qwen4-35b-a3b", "ad-iq2xxs", 1_048_576, 32_768,
                   "T4",
                   "10,82 GiB de pesos (AD-IQ2_XXS shard 1, sem o engram de 10,73 GiB e sem "
                   "visão) + 2 de runtime + 0,49 de KV q8_0 em 32K = 13,31, mais 1,0 = 14,31 "
                   "< 15 GiB da T4.",
                   kv_cache_dtype="q8_0"),
    ProfileContext("qwen4-35b-a3b-ad-iq3s", "qwen4-35b-a3b", "ad-iq3s", 1_048_576, 65_536, "L4",
                   "18,22 GiB de pesos (AD-IQ3_S shard 1, sem o engram de 10,73 GiB) + 0,84 "
                   "de visão + 2 de runtime + 0,98 de KV q8_0 em 64K = 22,04, mais 1,2 = "
                   "23,24 <= 24 GiB da L4.",
                   kv_cache_dtype="q8_0"),
    ProfileContext("qwen4-35b-a3b-ad-iq4xs", "qwen4-35b-a3b", "ad-iq4xs", 1_048_576,
                   524_288, "A100-40",
                   "21,08 GiB de pesos (AD-IQ4_XS shard 1, sem o engram de 11,92 GiB) + 0,84 "
                   "de visão + 2 de runtime + 7,82 de KV q8_0 em 512K = 31,74, mais 2,0 = "
                   "33,74 <= 40 GiB da A100-40.",
                   kv_cache_dtype="q8_0"),
    ProfileContext("qwen4-35b-a3b-ad-q4km", "qwen4-35b-a3b", "ad-q4km", 1_048_576, 524_288,
                   "A100-40",
                   "22,81 GiB de pesos (AD-Q4_K_M shard 1, sem o engram de 13,11 GiB) + 0,84 "
                   "de visão + 2 de runtime + 7,82 de KV q8_0 em 512K (b13084 PR #33682) = "
                   "33,47, mais 2,0 = 35,47 <= 40 GiB da A100-40.",
                   kv_cache_dtype="q8_0"),
    ProfileContext("qwen4-35b-a3b-ad-q6k", "qwen4-35b-a3b", "ad-q6k", 1_048_576, 1_048_576,
                   "A100-80",
                   "30,16 GiB de pesos (AD-Q6_K shard 1, sem o engram de 20,27 GiB) + 0,84 de "
                   "visão + 2 de runtime + 15,63 de KV q8_0 em 1M = 48,63, mais 4,0 = 52,63 "
                   "<= 80 GiB da A100-80.",
                   kv_cache_dtype="q8_0"),
    ProfileContext("qwen4-35b-a3b-sc117-q3", "qwen4-35b-a3b", "sc117-q3", 1_048_576, 65_536, "L4",
                   "18,03 GiB de pesos (SC117 UD-Q3_K_XL, sem o engram de 10,73 GiB) + 0,84 "
                   "de visão + 2 de runtime + 0,98 de KV q8_0 em 64K = 21,85, mais 1,2 = "
                   "23,05 <= 24 GiB da L4.",
                   kv_cache_dtype="q8_0"),
    ProfileContext("qwen4-35b-a3b-sc117-q4", "qwen4-35b-a3b", "sc117-q4", 1_048_576, 524_288,
                   "A100-40",
                   "23,02 GiB de pesos (SC117 UD-Q4_K_XL, sem o engram de 10,73 GiB) + 0,84 "
                   "de visão + 2 de runtime + 7,82 de KV q8_0 em 512K (b13084 PR #33682) = "
                   "33,68, mais 2,0 = 35,68 <= 40 GiB da A100-40; em A100-80 atinge 1M.",
                   kv_cache_dtype="q8_0"),
    ProfileContext("qwen4-35b-a3b-sc117-q6", "qwen4-35b-a3b", "sc117-q6", 1_048_576, 1_048_576,
                   "A100-80",
                   "28,36 GiB de pesos (SC117 UD-Q6_K_XL, sem o engram de 20,27 GiB) + 0,84 "
                   "de visão + 2 de runtime + 15,63 de KV q8_0 em 1M = 46,83, mais 4,0 = "
                   "50,83 <= 80 GiB da A100-80.",
                   kv_cache_dtype="q8_0"),

)


#: (profile_id, model_id, variant_id, max_model_len) — montado pela CLI a partir
#: dos perfis TOML; o catálogo não importa `config` para evitar ciclo.
ProfileRef = tuple[str, str, str, int]


def format_gpus(
    profile_refs: tuple[ProfileRef, ...] = (),
    *,
    numbered: bool = False,
    drafter_gibs: dict[str, float] | None = None,
    kv_cache_dtypes: dict[str, str | None] | None = None,
) -> str:
    lines = ["GPU | VRAM (GiB) | bf16 | VRAM aproximada | Perfis que cabem", ""]
    drafters = drafter_gibs or {}
    dtypes = kv_cache_dtypes or {}
    for index, gpu in enumerate(GPUS, 1):
        fits = []
        for profile_id, model_id, variant_id, max_len in profile_refs:
            result = check_fit(
                model_id,
                variant_id,
                gpu.id,
                max_len,
                kv_cache_dtype=dtypes.get(profile_id),
                drafter_gib=drafters.get(profile_id, 0.0),
            )
            if result.fits:
                fits.append(profile_id)
        aprox = "sim" if gpu.vram_approximate else "nao"
        prefix = f"{index}. " if numbered else ""
        lines.append(
            f"{prefix}{gpu.id} ({gpu.label}) | {gpu.vram_gib} | "
            f"{'sim' if gpu.bf16 else 'nao'} | {aprox} | {', '.join(fits) or '-'}"
        )
    lines += [
        "",
        f"Fonte VRAM: {GPU_SOURCE}",
        f"Nota Colab: {COLAB_GPU_SOURCE}",
    ]
    return "\n".join(lines)


def profile_context(profile_id: str) -> ProfileContext:
    for item in PROFILE_CONTEXTS:
        if item.profile_id == profile_id:
            return item
    raise ValueError(f"Perfil sem contexto registrado no catálogo: {profile_id!r}")


def context_limit(model_id: str, variant_id: str) -> int:
    """Maior contexto que a variante declara servir (0 = sem limite conhecido).

    `context_doc` é o máximo documentado; quando a página não publica um (ou a
    variante é de imagem), cai em `Variant.context`.
    """
    variant = variant_by_id(model_id, variant_id)
    return variant.context_doc or variant.context


def served_contexts_for(model_id: str, variant_id: str) -> tuple[int, ...]:
    """Contextos efetivamente servidos pelos perfis de uma variante."""
    values = tuple(
        sorted(
            {
                item.context_served
                for item in PROFILE_CONTEXTS
                if item.model_id == model_id and item.variant_id == variant_id
            }
        )
    )
    return values or (variant_by_id(model_id, variant_id).context,)


def format_models() -> str:
    """Mostre contexto documentado E contexto servido — números distintos."""
    header = (
        "Modelo | Fornecedor | Runtime | Variante | Memoria (GiB) | Contexto doc | "
        "Contexto servido | GPU minima | Status"
    )
    lines = [header, ""]
    for model in MODELS:
        for variant in model.variants:
            status = "disponivel" if variant.available else "NAO CABE EM GPU UNICA DO COLAB"
            doc = str(variant.context_doc) if variant.context_doc else "n/a"
            served = ", ".join(str(value) for value in served_contexts_for(model.id, variant.id))
            if model.runtime in NON_CHAT_RUNTIMES:
                served = "n/a (imagem)" if model.runtime == "image" else "n/a (fala)"
            lines.append(
                f"{model.id} | {model.provider} | {model.runtime} | "
                f"{variant.id} ({variant.label}) | {variant.memory_gib:g} | {doc} | "
                f"{served} | {variant.min_gpu} | {status}"
            )
            if variant.context_doc and variant.context_doc > variant.context:
                lines.append(f"  -> reducao documentada: {variant.context_reason}")
            if not variant.available:
                lines.append(f"  -> {variant.reason}")
    lines += [
        "",
        "Contexto servido = valor do perfil (usado na checagem de compatibilidade); "
        "contexto doc = maximo da pagina oficial. Motivos de reducao: "
        "PROFILE_CONTEXTS e Variant.context_reason (documentacao consultada em "
        + DOCS_CHECKED_ON
        + ").",
        "Fontes: " + ", ".join(dict.fromkeys(m.source for m in MODELS)),
        "Fontes de reasoning e geracao: " + ", ".join(
            dict.fromkeys(
                m.reasoning_source or m.generation_source
                for m in MODELS
                if m.reasoning_source or m.generation_source
            )
        ),
        "Fontes de fornecedor: " + ", ".join(PROVIDER_SOURCES[m.id] for m in MODELS),
    ]
    return "\n".join(lines)


@dataclass(frozen=True)
class CompatibilityResult:
    fits: bool
    required_gib: float
    available_gib: float
    gpu_id: str
    alternatives: tuple[str, ...]
    reason: str = ""
    #: Folga mínima exigida para esta GPU (`vram_headroom_gib`).
    headroom_gib: float = 0.0


def gpu_by_id(gpu_id: str) -> Gpu:
    for gpu in GPUS:
        if gpu.id == gpu_id:
            return gpu
    raise ValueError(f"GPU desconhecida: {gpu_id!r}")


def resolve_gpu(colab_gpu: str, high_mem: bool = False) -> Gpu:
    """Traduza o valor de `config.toml` para um ID do catálogo."""
    label = colab_gpu.strip().upper()
    if label == "A100":
        return gpu_by_id("A100-80" if high_mem else "A100-40")
    for gpu in GPUS:
        if label in {name.upper() for name in gpu.colab_names}:
            return gpu
    raise ValueError(f"GPU do Colab desconhecida: {colab_gpu!r}")


def colab_settings_for_gpu(gpu_id: str) -> tuple[str, bool]:
    """Traduza um ID do catálogo para os campos `gpu`/`gpu_high_mem` do config.toml.

    `resolve_gpu` faz o caminho de volta. O mapeamento não é identidade: no
    Colab, A100-40 e A100-80 são o mesmo `gpu=A100`, distinguidas por `high_mem`.
    """
    gpu = gpu_by_id(gpu_id)
    return gpu.colab_names[0], gpu.id == "A100-80"


def model_by_id(model_id: str) -> ModelEntry:
    for model in MODELS:
        if model.id == model_id:
            return model
    raise ValueError(f"Modelo desconhecido no catálogo: {model_id!r}")


def variant_by_id(model_id: str, variant_id: str) -> Variant:
    for variant in model_by_id(model_id).variants:
        if variant.id == variant_id:
            return variant
    raise ValueError(f"Variante {variant_id!r} desconhecida para {model_id!r}")


def effective_kv_dtype(runtime: str, declared: str | None) -> str:
    """dtype que o runtime realmente usa para o KV.

    `llama-cpp` só usa `q8_0` ou `f16` (o default `"fp8"` de `Config` pertence
    ao vLLM e aqui cai no default `f16`); `vllm` recebe `--kv-cache-dtype` e
    `strata` recebe `--kv`, ambos com o valor do perfil. Sem valor declarado,
    cada um cai no próprio default (`KV_CACHE_RUNTIME_DEFAULT`).
    """
    candidate = (declared or "").strip().lower()
    if runtime == "llama-cpp":
        if candidate in LLAMA_KV_DTYPES:
            return candidate
        return KV_CACHE_RUNTIME_DEFAULT["llama-cpp"]
    if runtime not in ("vllm", "strata"):
        return KV_CACHE_RUNTIME_DEFAULT.get(runtime, "f16")
    if candidate in KV_CACHE_DTYPE_FACTORS:
        return candidate
    # Sem valor declarado, o argv do worker usa o default do runtime.
    return KV_CACHE_RUNTIME_DEFAULT.get(runtime, "f16")


def kv_cache_gib(
    max_model_len: int,
    model: ModelEntry | None = None,
    *,
    kv_cache_dtype: str | None = None,
    runtime: str = "",
) -> float:
    """KV em GiB para `max_model_len`, no dtype que o runtime usa de fato.

    Sem `runtime` explícito a conta assume **f16** (o mais conservador): um
    chamador que esqueça o argumento não subestima VRAM. `vllm` e `strata` usam
    8 bits (`fp8`) por padrão; `llama-cpp` só desce para `q8_0` quando o perfil
    declara `kv_cache_dtype = "q8_0"`.

    Com `model.kv_shape` a conta segue a arquitetura (`KvProfile.cache_gib`):
    só as camadas de atenção completa crescem com o contexto. Sem `kv_shape`,
    vale o heurístico de `KV_CACHE_GIB_PER_32K` — conservador, não medido.
    """
    if max_model_len <= 0:
        return MIN_KV_CACHE_GIB
    dtype = effective_kv_dtype(runtime, kv_cache_dtype)
    factor = KV_CACHE_DTYPE_FACTORS.get(dtype, 1.0)
    shape = getattr(model, "kv_shape", None)
    if shape is not None:
        return shape.cache_gib(max_model_len, factor)
    return max(MIN_KV_CACHE_GIB, KV_CACHE_GIB_PER_32K * factor * max_model_len / 32768)


def vram_headroom_gib(vram_gib: float) -> float:
    """Folga exigida para driver, contexto CUDA, alocadores e fragmentação."""
    return round(max(VRAM_HEADROOM_MIN_GIB, VRAM_HEADROOM_FRACTION * vram_gib), 2)


def kv_shape_note(model: ModelEntry | None) -> str:
    """Procedência do KV: arquitetura datada do `config.json` ou heurístico.

    O texto é o que a interface usa para dizer de onde veio o número — sem isso
    um KV de 0,58 GiB parece um chute ao lado do heurístico de 2 GiB.
    """
    shape = getattr(model, "kv_shape", None)
    if shape is None:
        return (
            f"heurístico de {KV_CACHE_GIB_PER_32K:g} GiB por 32K (não medido: "
            "o modelo não tem `kv_shape` no catálogo)"
        )
    return (
        f"arquitetura: {shape.layers_full} camadas de atenção completa + "
        f"{shape.layers_local} "
        + (
            "lineares (estado recorrente fixo, sem KV por token)"
            if shape.window == 0
            else f"com janela de {shape.window} tokens"
        )
        + (
            f"; índice QSA: {shape.indexer_rows}×{shape.indexer_head_dim} por "
            "camada de atenção completa"
            if shape.indexer_rows
            else ""
        )
        + f"; fonte {shape.source} ({shape.checked_at})"
    )


def required_vram_gib(
    variant: Variant,
    max_model_len: int,
    runtime: str = "",
    *,
    kv_cache_dtype: str | None = None,
    model: ModelEntry | None = None,
    drafter_gib: float = 0.0,
) -> float:
    """Pesos + projetor de visão + runtime + KV + drafter; sem folga.

    `model` é a entrada do catálogo: é dela que sai o `kv_shape` (quando existe)
    — sem ele a conta cai no heurístico de 2 GiB/32K. `drafter_gib` é o custo do
    drafter DSpark que o perfil carrega (`catalog.drafter_gib(worker)`).
    """
    kv = (
        0.0
        if not has_kv_cache(runtime)
        else kv_cache_gib(
            max_model_len, model, kv_cache_dtype=kv_cache_dtype, runtime=runtime
        )
    )
    return round(
        variant.memory_gib
        + variant.vision_gib
        + RUNTIME_RESERVE_GIB
        + variant.overhead_gib
        + kv
        + drafter_gib,
        2,
    )


def _fits(
    variant: Variant,
    runtime: str,
    gpu: Gpu,
    max_model_len: int,
    kv_cache_dtype: str | None = None,
    model: ModelEntry | None = None,
    drafter_gib: float = 0.0,
) -> bool:
    """Pesos + visão + runtime + KV + drafter precisam caber com a folga da GPU."""
    required = required_vram_gib(
        variant,
        max_model_len,
        runtime,
        kv_cache_dtype=kv_cache_dtype,
        model=model,
        drafter_gib=drafter_gib,
    )
    # `<` e não `<=`: com igualdade a folga é zero, que é justamente o caso que
    # a folga existe para reprovar.
    return variant.available and required + vram_headroom_gib(gpu.vram_gib) < gpu.vram_gib


def max_fitting_context(
    model_id: str,
    variant_id: str,
    gpu_id: str,
    *,
    kv_cache_dtype: str | None = None,
    drafter_gib: float = 0.0,
    step: int = 1024,
) -> int:
    """Maior contexto múltiplo de `step` que cabe na GPU, até o limite documentado.

    O KV cresce com o contexto e `_fits` é monotônico nele, então a busca é
    binária. `context_limit` é o teto: pedir mais continua sendo recusado por
    `validate_context_limit`. Devolve 0 quando nem o menor contexto cabe.
    """
    variant = variant_by_id(model_id, variant_id)
    entry = model_by_id(model_id)
    gpu = gpu_by_id(gpu_id)
    if not variant.available:
        return 0
    if not has_kv_cache(entry.runtime):
        # Difusão e TTS não têm janela autoregressiva: 1 é a sentinela.
        return 1 if _fits(
            variant, entry.runtime, gpu, 1, kv_cache_dtype, entry, drafter_gib
        ) else 0
    limite = context_limit(model_id, variant_id)
    if limite <= 0:
        return 0
    if limite <= step:
        return limite if _fits(
            variant, entry.runtime, gpu, limite, kv_cache_dtype, entry, drafter_gib
        ) else 0
    low, high = 1, limite // step
    best = 0
    while low <= high:
        middle = (low + high) // 2
        context = middle * step
        if _fits(
            variant, entry.runtime, gpu, context, kv_cache_dtype, entry, drafter_gib
        ):
            best = context
            low = middle + 1
        else:
            high = middle - 1
    return best


def min_gpu_for(
    model_id: str,
    variant_id: str,
    max_model_len: int,
    *,
    kv_cache_dtype: str | None = None,
    drafter_gib: float = 0.0,
) -> str:
    """Menor GPU do catálogo que comporta a variante NO contexto do perfil.

    `Variant.min_gpu` é calibrado no menor contexto servido; exibir esse valor
    como "GPU mínima" num perfil de 131K produzia "Exige pelo menos L4; não cabe
    em L4". Quando nenhuma GPU comporta, devolve a maior (o chamador mostra o
    motivo de `check_fit`).

    `kv_cache_dtype` e `drafter_gib` entram na conta para que a GPU exibida use
    o MESMO orçamento do `check_fit` do perfil: sem o dtype, a função assumia
    f16 e podia devolver uma GPU que o perfil (com o KV em 8 bits) reprova — ou,
    no caso inverso, uma GPU que o `fp16` declarado não comporta.
    """
    order = sorted(GPUS, key=lambda gpu: (gpu.vram_gib, gpu.id))
    for gpu in order:
        if check_fit(
            model_id,
            variant_id,
            gpu.id,
            max_model_len,
            kv_cache_dtype=kv_cache_dtype,
            drafter_gib=drafter_gib,
        ).fits:
            return gpu.id
    return order[-1].id


def check_fit(
    model_id: str,
    variant_id: str,
    gpu_id: str,
    max_model_len: int = 32768,
    *,
    kv_cache_dtype: str | None = None,
    drafter_gib: float = 0.0,
) -> CompatibilityResult:
    """Verifique se a variante cabe na GPU declarada, sem realocar nada."""
    variant = variant_by_id(model_id, variant_id)
    gpu = gpu_by_id(gpu_id)
    entry = model_by_id(model_id)
    runtime = entry.runtime
    required = required_vram_gib(
        variant,
        max_model_len,
        runtime,
        kv_cache_dtype=kv_cache_dtype,
        model=entry,
        drafter_gib=drafter_gib,
    )
    headroom = vram_headroom_gib(gpu.vram_gib)
    alternatives: list[str] = []
    if variant.available:
        for other in entry.variants:
            if other.id == variant.id or not other.available:
                continue
            if _fits(
                other, runtime, gpu, max_model_len, kv_cache_dtype, entry, drafter_gib
            ):
                alternatives.append(f"{model_id}:{other.id}")
    fits = _fits(
        variant, runtime, gpu, max_model_len, kv_cache_dtype, entry, drafter_gib
    )
    reason = ""
    if not variant.available:
        reason = variant.reason
    elif not fits:
        kv = (
            0.0
            if not has_kv_cache(runtime)
            else kv_cache_gib(
                max_model_len,
                entry,
                kv_cache_dtype=kv_cache_dtype,
                runtime=runtime,
            )
        )
        dtype = effective_kv_dtype(runtime, kv_cache_dtype)
        cache = (
            "sem KV autoregressivo"
            if not has_kv_cache(runtime)
            else f"KV ~{kv:.2f} GiB em {dtype}" if dtype else f"KV ~{kv:.2f} GiB"
        )
        if entry.kv_shape is not None:
            shape = entry.kv_shape
            janela = (
                "camadas lineares sem KV por token"
                if shape.window == 0
                else f"janela de {shape.window}"
            )
            cache += (
                f" calculado pela arquitetura ({shape.layers_full} camadas "
                f"de atenção completa, {janela})"
            )
        visao = f" + visão {variant.vision_gib:g}" if variant.vision_gib else ""
        overhead = (
            f" + pipeline {variant.overhead_gib:g}" if variant.overhead_gib else ""
        )
        drafter = f" + drafter {drafter_gib:g}" if drafter_gib else ""
        reason = (
            f"{variant.label} precisa de ~{required:.2f} GiB "
            f"(pesos {variant.memory_gib:g}{visao} + runtime {RUNTIME_RESERVE_GIB:g} + "
            f"{cache}{overhead}{drafter}) mais {headroom:.1f} GiB de margem, "
            f"mas {gpu.label} tem {gpu.vram_gib} GiB utilizáveis."
        )
    return CompatibilityResult(
        fits=fits,
        required_gib=required,
        available_gib=float(gpu.vram_gib),
        gpu_id=gpu.id,
        alternatives=tuple(alternatives),
        reason=reason,
        headroom_gib=headroom,
    )


# ---------------------------------------------------------------------------
# Seleção de GPU: funções puras (a camada Typer só pergunta e imprime).
# ---------------------------------------------------------------------------


def _invalid_gpu_message(choice: str) -> str:
    return (
        f"Invalid GPU {choice!r}. Accepted IDs: "
        + ", ".join(gpu.id for gpu in GPUS)
        + ". You can also enter the number shown in the GPU list."
    )


def parse_gpu_choice(choice: str) -> Gpu:
    """Aceite o número exibido ou um ID exato do catálogo, sem efeito colateral."""
    raw = choice.strip()
    if raw.isdigit():
        index = int(raw)
        if 1 <= index <= len(GPUS):
            return GPUS[index - 1]
        raise ValueError(_invalid_gpu_message(choice))
    try:
        return gpu_by_id(raw.upper())
    except ValueError:
        pass
    # `resolve_gpu` traduz nomes do Colab, onde "A100" é ambíguo (40 ou 80).
    # Reutilizamos essa tradução para reconhecer aliases, mas nunca a usamos
    # para escolher uma GPU automaticamente: só IDs exatos são aceitos.
    with contextlib.suppress(ValueError):
        resolve_gpu(raw)
    raise ValueError(_invalid_gpu_message(choice))


@dataclass(frozen=True)
class CompatibleVariant:
    model_id: str
    runtime: str
    variant_id: str
    variant_label: str
    required_gib: float
    available_gib: float
    context_doc: int
    context_served: int
    profile_id: str  # vazio quando a variante não tem perfil em PROFILE_CONTEXTS


@dataclass(frozen=True)
class CompatibleSelection:
    gpu_id: str
    rows: tuple[CompatibleVariant, ...]
    dropped_for_memory: int

    @property
    def compatible_count(self) -> int:
        return len(self.rows)


def compatible_variants(
    gpu_id: str,
    drafters: dict[str, float] | None = None,
    kv_dtypes: dict[str, str | None] | None = None,
) -> CompatibleSelection:
    """Filtre variantes disponíveis pela maior janela que cabe na GPU.

    Para cada perfil de uma variante, `max_fitting_context` calcula o maior
    contexto que o orçamento permite, até o máximo documentado. A variante
    entra com o maior contexto entre os perfis; empate prefere o perfil que já
    serve aquele contexto e depois o registrado para a própria GPU. O contexto
    exibido é o otimizado, não o `max_model_len` fixo do perfil.

    `drafters` mapeia profile_id -> GiB do drafter DSpark e `kv_dtypes` mapeia
    profile_id -> `kv_cache_dtype` declarado. O catálogo não lê `[worker]`
    (a tabela vive no perfil, e `config` importa este módulo), então quem chama
    passa os dois mapas.
    """
    gpu = gpu_by_id(gpu_id)
    custo_drafter = drafters or {}
    dtypes = kv_dtypes or {}
    rows: list[CompatibleVariant] = []
    dropped = 0
    for model in MODELS:
        for variant in model.variants:
            if not variant.available:
                continue
            candidates: list[tuple[int, int, int, str, int, CompatibilityResult]] = []
            refs = [
                item
                for item in PROFILE_CONTEXTS
                if item.model_id == model.id and item.variant_id == variant.id
            ]
            if not refs:
                context = max_fitting_context(model.id, variant.id, gpu.id)
                if context:
                    fit = check_fit(model.id, variant.id, gpu.id, context)
                    candidates.append((0, 1, 1, "", context, fit))
            else:
                vistos: set[str] = set()
                for ref in refs:
                    if ref.profile_id in vistos:
                        continue
                    vistos.add(ref.profile_id)
                    drafter = custo_drafter.get(ref.profile_id, 0.0)
                    dtype = dtypes.get(ref.profile_id)
                    context = max_fitting_context(
                        model.id,
                        variant.id,
                        gpu.id,
                        kv_cache_dtype=dtype,
                        drafter_gib=drafter,
                    )
                    if not context:
                        continue
                    fit = check_fit(
                        model.id,
                        variant.id,
                        gpu.id,
                        context,
                        kv_cache_dtype=dtype,
                        drafter_gib=drafter,
                    )
                    candidates.append(
                        (
                            -context,
                            0 if ref.context_served >= context else 1,
                            0 if ref.gpu_id == gpu.id else 1,
                            ref.profile_id,
                            context,
                            fit,
                        )
                    )
            if not candidates:
                dropped += 1
                continue
            _negative_context, _serves, _exact_gpu, profile_id, context, fit = min(
                candidates, key=lambda item: item[:4]
            )
            rows.append(
                CompatibleVariant(
                    model_id=model.id,
                    runtime=model.runtime,
                    variant_id=variant.id,
                    variant_label=variant.label,
                    required_gib=fit.required_gib,
                    available_gib=fit.available_gib,
                    context_doc=variant.context_doc,
                    context_served=context,
                    profile_id=profile_id,
                )
            )
    return CompatibleSelection(gpu.id, tuple(rows), dropped)


def format_compatible_models(
    gpu_id: str,
    packages: dict[str, str] | None = None,
    drafters: dict[str, float] | None = None,
    kv_dtypes: dict[str, str | None] | None = None,
) -> str:
    """Tabela de compatíveis no mesmo estilo de colunas de `format_models`.

    `packages` mapeia profile_id -> publicador dos pesos (derivado do repositório
    de onde o byom baixa). A coluna "Pacote" só aparece quando algum perfil desta
    GPU publica os pesos em nome de outra org — repetir a coluna com o mesmo
    valor do fornecedor seria ruído. `drafters` leva o custo do drafter DSpark
    por perfil e `kv_dtypes` o dtype de KV declarado, ambos para o orçamento
    (ver `compatible_variants`).
    """
    selection = compatible_variants(gpu_id, drafters, kv_dtypes)
    gpu = gpu_by_id(gpu_id)
    pacotes = packages or {}
    linha_pacote = {
        row.profile_id: pacotes.get(row.profile_id, "") for row in selection.rows
    }
    mostrar_pacote = any(
        pacote and pacote != model_by_id(row.model_id).provider
        for row in selection.rows
        for pacote in (linha_pacote[row.profile_id],)
    )
    header = "Modelo | Fornecedor |"
    if mostrar_pacote:
        header += " Pacote |"
    header += (
        " Runtime | Variante | Memoria (GiB) | VRAM (GiB) | "
        "Contexto doc | Contexto servido | Perfil"
    )
    lines = [
        f"GPU: {gpu.id} ({gpu.label}) — {gpu.vram_gib} GiB VRAM aproximada.",
        "",
        header,
        "",
    ]
    for row in selection.rows:
        doc = str(row.context_doc) if row.context_doc else "n/a"
        served = (
            "n/a (imagem)"
            if row.runtime == "image"
            else "n/a (fala)" if row.runtime == "tts" else str(row.context_served)
        )
        profile = row.profile_id or "n/a (sem perfil)"
        celulas = [row.model_id, model_by_id(row.model_id).provider]
        if mostrar_pacote:
            celulas.append(linha_pacote[row.profile_id] or "n/a")
        celulas.extend(
            [
                row.runtime,
                f"{row.variant_id} ({row.variant_label})",
                f"{row.required_gib:g}",
                f"{row.available_gib:g}",
                doc,
                served,
                profile,
            ]
        )
        lines.append(" | ".join(celulas))
    lines += [
        "",
        f"Summary: {selection.compatible_count} compatible variant(s); "
        f"{selection.dropped_for_memory} discarded for insufficient VRAM.",
        "Unavailable catalog variants are excluded from the table and from both counts.",
        f"Fonte VRAM: {GPU_SOURCE}",
    ]
    return "\n".join(lines)


def _check_kv_shape(model_id: str, shape: KvProfile) -> None:
    """Invariantes do `kv_shape`: números positivos e fonte datada."""
    if min(shape.kv_heads, shape.head_dim, shape.bytes_per_elem) <= 0:
        raise ValueError(f"kv_shape inválido (heads/dim/bytes): {model_id}")
    if shape.layers_full < 0 or shape.layers_local < 0 or not shape.layers_total:
        raise ValueError(f"kv_shape sem camadas: {model_id}")
    if shape.layers_local and shape.window < 0:
        raise ValueError(f"kv_shape com camadas locais e sem janela: {model_id}")
    if shape.indexer_rows < 0 or shape.indexer_head_dim < 0:
        raise ValueError(f"kv_shape com índice negativo: {model_id}")
    if bool(shape.indexer_rows) != bool(shape.indexer_head_dim):
        raise ValueError(f"kv_shape com índice incompleto: {model_id}")
    if not shape.source or not shape.checked_at:
        raise ValueError(f"kv_shape sem fonte datada: {model_id}")


def validate_catalog() -> None:
    """Falhe rápido se o catálogo tiver IDs duplicados ou números impossíveis."""
    seen_gpus: set[str] = set()
    for gpu in GPUS:
        if gpu.id in seen_gpus or gpu.vram_gib <= 0 or not gpu.colab_names:
            raise ValueError(f"GPU inválida no catálogo: {gpu.id}")
        seen_gpus.add(gpu.id)
    seen_models: set[str] = set()
    for model in MODELS:
        if model.id in seen_models or model.runtime not in RUNTIMES or not model.source:
            raise ValueError(f"Modelo inválido no catálogo: {model.id}")
        if not model.provider.strip():
            raise ValueError(f"Modelo sem fornecedor declarado: {model.id}")
        if model.id not in PROVIDER_SOURCES:
            raise ValueError(f"Fornecedor sem fonte registrada: {model.id}")
        if model.kv_shape is not None:
            _check_kv_shape(model.id, model.kv_shape)
        seen_models.add(model.id)
        if model.reasoning_effort is not None and model.reasoning_effort not in REASONING_EFFORTS:
            raise ValueError(f"reasoning_effort não documentado: {model.id}")
        if model.reasoning_effort is not None and not model.reasoning_source:
            raise ValueError(f"reasoning_effort sem fonte: {model.id}")
        if model.thinking is not None and not model.thinking.source:
            raise ValueError(f"Política de thinking sem fonte: {model.id}")
        for key in model.generation_defaults:
            if key not in GENERATION_DEFAULT_FIELDS:
                raise ValueError(f"Padrão de geração inválido: {model.id}:{key}")
        if model.generation_defaults and not model.generation_source:
            raise ValueError(f"Padrões de geração sem fonte: {model.id}")
        if model.generation_defaults:
            defaults = model.generation_defaults
            if not set(defaults) >= GENERATION_REQUIRED_DEFAULT_FIELDS:
                raise ValueError(f"Padrões de geração incompletos: {model.id}")
            steps = defaults["steps"]
            if isinstance(steps, bool) or not isinstance(steps, int) or not 1 <= steps <= 1000:
                raise ValueError(f"Padrão de geração inválido: {model.id}:steps")
            guidance = defaults["guidance"]
            if (
                isinstance(guidance, bool)
                or not isinstance(guidance, (int, float))
                or not 0 < guidance <= 1000
            ):
                raise ValueError(f"Padrão de geração inválido: {model.id}:guidance")
            if "sample_method" in defaults:
                method = defaults["sample_method"]
                if (
                    not isinstance(method, str)
                    or not method
                    or method != method.strip()
                    or any(char.isspace() for char in method)
                ):
                    raise ValueError(f"Padrão de geração inválido: {model.id}:sample_method")
            if "custom_sigmas" in defaults:
                sigmas = defaults["custom_sigmas"]
                if (
                    not isinstance(sigmas, list)
                    or not 2 <= len(sigmas) <= 1001
                    or any(
                        isinstance(value, bool)
                        or not isinstance(value, (int, float))
                        or (isinstance(value, float) and not math.isfinite(value))
                        or value < 0
                        for value in sigmas
                    )
                    or sigmas[-1] != 0.0
                ):
                    raise ValueError(
                        f"Padrão de geração inválido: {model.id}:custom_sigmas"
                    )
        seen_variants: set[str] = set()
        for variant in model.variants:
            if variant.id in seen_variants or variant.memory_gib <= 0 or variant.context < 0:
                raise ValueError(f"Variante inválida: {model.id}:{variant.id}")
            if variant.context_doc < 0 or (
                variant.context_doc and variant.context > variant.context_doc
            ):
                raise ValueError(f"Contexto servido acima do documentado: {model.id}:{variant.id}")
            if variant.min_gpu not in seen_gpus:
                raise ValueError(f"GPU mínima desconhecida: {variant.min_gpu}")
            if not variant.available and not variant.reason:
                raise ValueError(f"Variante indisponível sem motivo: {model.id}:{variant.id}")
            if variant.context_doc > variant.context and not variant.context_reason:
                raise ValueError(f"Redução de contexto sem motivo: {model.id}:{variant.id}")
            if variant.vision_gib < 0:
                raise ValueError(f"Custo de visão negativo: {model.id}:{variant.id}")
            # Invariante do orçamento: a GPU mínima declarada precisa comportar a
            # variante no MENOR contexto servido por algum perfil, com a folga
            # exigida (o contexto de referência pode exigir uma GPU maior).
            matching = [
                item
                for item in PROFILE_CONTEXTS
                if item.model_id == model.id and item.variant_id == variant.id
            ]
            if matching:
                smallest = min(matching, key=lambda item: item.context_served)
                menor_ctx = smallest.context_served
                menor_kv = smallest.kv_cache_dtype
            else:
                menor_ctx = variant.context
                menor_kv = None
            if variant.available and not check_fit(
                model.id, variant.id, variant.min_gpu, menor_ctx, kv_cache_dtype=menor_kv
            ).fits:
                raise ValueError(
                    f"Variante não cabe na GPU mínima: {model.id}:{variant.id}"
                )
            seen_variants.add(variant.id)
    seen_profiles: set[str] = set()
    for item in PROFILE_CONTEXTS:
        if item.profile_id in seen_profiles:
            raise ValueError(f"Perfil duplicado em PROFILE_CONTEXTS: {item.profile_id}")
        seen_profiles.add(item.profile_id)
        variant = variant_by_id(item.model_id, item.variant_id)
        if item.context_doc != variant.context_doc or item.context_served > item.context_doc > 0:
            raise ValueError(f"Contexto inconsistente no perfil: {item.profile_id}")
        if variant.context and item.context_served != variant.context and len(
            served_contexts_for(item.model_id, item.variant_id)
        ) == 1:
            raise ValueError(f"Contexto servido do perfil divergente: {item.profile_id}")
        if gpu_by_id(item.gpu_id).vram_gib < gpu_by_id(variant.min_gpu).vram_gib:
            raise ValueError(f"GPU do perfil abaixo da mínima da variante: {item.profile_id}")
        if item.context_doc > item.context_served and not item.reason:
            raise ValueError(f"Redução de contexto do perfil sem motivo: {item.profile_id}")
        # Nenhum perfil pode declarar uma GPU em que não cabe sob a regra de folga.
        if not check_fit(
            item.model_id,
            item.variant_id,
            item.gpu_id,
            item.context_served,
            kv_cache_dtype=item.kv_cache_dtype,
        ).fits:
            raise ValueError(f"Perfil não cabe na GPU declarada: {item.profile_id}")


validate_catalog()
