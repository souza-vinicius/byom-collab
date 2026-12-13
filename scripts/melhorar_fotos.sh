#!/usr/bin/env bash
# Envia as fotos 1..N para o modelo de imagem do byom e salva o resultado em
# output/, usando edição de imagem + hires fix para melhorar a qualidade e
# ampliar a resolução. O script pergunta apenas a quantidade de fotos.
#
# Uso, a partir da raiz do repositório:
#   ./scripts/melhorar_fotos.sh
#
# Entrada:  fotos/1.jpg, fotos/2.jpg, ... (jpg, jpeg, png ou webp; aceita
#           nomes com zero à esquerda, como 01.jpg).
# Saída:    output/1.png, output/2.png, ... (mesmo nome-base da entrada).
set -euo pipefail

# ---------------------------------------------------------------------------
# Configuração editável
# ---------------------------------------------------------------------------

# Pasta com as fotos de entrada.
PASTA_ENTRADA="${PASTA_ENTRADA:-fotos}"

# Pasta onde as imagens melhoradas serão salvas.
PASTA_SAIDA="${PASTA_SAIDA:-output}"

# API do worker. O proxy local do byom escuta em 127.0.0.1:4000.
API_URL="${API_URL:-http://127.0.0.1:4000/v1}"

# Prompt que guia o modelo. Edite livremente.
PROMPT="Restore and enhance this photograph to high resolution. Preserve the person's identity, facial features, pose, framing and colors. Add natural skin texture, sharp fine details, realistic lighting, accurate colors and clean edges. Photorealistic, high quality, no artifacts."

# O que o modelo deve evitar.
PROMPT_NEGATIVO="low resolution, blurry, noise, jpeg artifacts, oversmoothed skin, plastic skin, distorted face, deformed hands, extra fingers, watermark, text, logo"

# Lado maior da resolução de trabalho do primeiro passe, em pixels.
# 1024 é a resolução nativa do Qwen-Image; com FATOR_ALTA=2 a saída fica ~2048.
LADO_BASE="${LADO_BASE:-1024}"

# Fator do segundo passe (hires fix): 2.0 dobra o lado maior; 1.0 desliga.
FATOR_ALTA="${FATOR_ALTA:-2.0}"

# Força do img2img no primeiro passe (0..1). Menor preserva mais a foto;
# maior deixa o modelo recriar mais detalhes. Builds que usam a foto apenas
# como referência de edição ignoram este campo.
FORCA="${FORCA:-0.35}"

# Força do segundo passe de alta resolução (0..1). Menor preserva mais.
FORCA_ALTA="${FORCA_ALTA:-0.25}"

# Passos e guidance. Vazio usa o padrão do servidor/modelo.
# Exemplos: PASSOS=8 e GUIA=1.0 para o checkpoint Turbo.
PASSOS="${PASSOS:-}"
GUIA="${GUIA:-}"

# Formato de saída: png (sem perda) ou jpeg.
FORMATO_SAIDA="${FORMATO_SAIDA:-png}"

# Tempo máximo por foto, em segundos. O gateway corta requisições non-stream
# em 600 s; o teto maior aqui só evita espera infinita em caso de travamento.
TIMEOUT_S="${TIMEOUT_S:-900}"

# ---------------------------------------------------------------------------
# Fim da configuração editável
# ---------------------------------------------------------------------------

die() {
  printf 'erro: %s\n' "$*" >&2
  exit 1
}

command -v curl >/dev/null 2>&1 || die "curl não encontrado"
command -v python3 >/dev/null 2>&1 || die "python3 não encontrado"
python3 -c 'from PIL import Image' >/dev/null 2>&1 \
  || die "Pillow não encontrado (instale com: python3 -m pip install Pillow)"

[[ -d "$PASTA_ENTRADA" ]] || die "pasta de entrada não encontrada: $PASTA_ENTRADA"

API_URL="${API_URL%/}"

ENTRADA_ABS=$(cd "$PASTA_ENTRADA" && pwd -P)
mkdir -p "$PASTA_SAIDA" || die "não foi possível criar a pasta de saída: $PASTA_SAIDA"
SAIDA_ABS=$(cd "$PASTA_SAIDA" && pwd -P)
[[ "$ENTRADA_ABS" != "$SAIDA_ABS" ]] \
  || die "PASTA_SAIDA deve ser diferente de PASTA_ENTRADA"

FORMATO_SAIDA="${FORMATO_SAIDA,,}"
case "$FORMATO_SAIDA" in
  png) EXTENSAO_SAIDA="png" ;;
  jpeg | jpg)
    FORMATO_SAIDA="jpeg"
    EXTENSAO_SAIDA="jpg"
    ;;
  *) die "FORMATO_SAIDA deve ser 'png' ou 'jpeg'" ;;
esac

read -r -p "Quantas fotos? " QUANTIDADE
[[ "$QUANTIDADE" =~ ^[0-9]+$ ]] || die "informe um número inteiro maior que zero"
QUANTIDADE=$((10#$QUANTIDADE))
(( QUANTIDADE > 0 )) || die "informe um número inteiro maior que zero"

# Valida os parâmetros e monta o JSON nativo embutido no prompt. O endpoint de
# edição repassa o corpo sem reescrever, então strength/hires precisam ir aqui.
EXTRA_JSON=$(
  python3 - "$FORCA" "$PROMPT_NEGATIVO" "$FATOR_ALTA" "$FORCA_ALTA" \
    "$PASSOS" "$GUIA" "$LADO_BASE" <<'PY'
import json
import sys

forca, negativo, fator, forca_alta, passos, guia, lado_base = sys.argv[1:8]


def numero(nome, bruto, minimo, maximo):
    try:
        valor = float(bruto)
    except ValueError:
        sys.exit(f"erro: {nome} deve ser numérico")
    if not minimo <= valor <= maximo:
        sys.exit(f"erro: {nome} deve estar entre {minimo} e {maximo}")
    return valor


forca = numero("FORCA", forca, 0.0, 1.0)
forca_alta = numero("FORCA_ALTA", forca_alta, 0.0, 1.0)
fator = numero("FATOR_ALTA", fator, 1.0, 4.0)

try:
    lado_base = int(lado_base)
except ValueError:
    sys.exit("erro: LADO_BASE deve ser inteiro")
if not 256 <= lado_base <= 4096 or lado_base % 64:
    sys.exit("erro: LADO_BASE deve estar entre 256 e 4096 e ser múltiplo de 64")

payload = {"strength": forca, "negative_prompt": negativo}

if fator > 1:
    payload["hires"] = {
        "enabled": True,
        "upscaler": "Lanczos",
        "scale": fator,
        "denoising_strength": forca_alta,
        "steps": 0,
    }

sample = {}
if passos:
    try:
        passos = int(passos)
    except ValueError:
        sys.exit("erro: PASSOS deve ser inteiro")
    if not 1 <= passos <= 1000:
        sys.exit("erro: PASSOS deve estar entre 1 e 1000")
    sample["sample_steps"] = passos
if guia:
    guia = numero("GUIA", guia, 0.01, 1000.0)
    sample["guidance"] = {"txt_cfg": guia}
if sample:
    payload["sample_params"] = sample

print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
PY
) || exit 1

PROMPT_COMPLETO="$PROMPT <sd_cpp_extra_args>$EXTRA_JSON</sd_cpp_extra_args>"

# Garante que a API está de pé antes de processar o lote.
if ! curl --silent --show-error --fail --max-time 10 "$API_URL/models" >/dev/null; then
  die "API não respondeu em $API_URL/models. A sessão do byom está ativa?"
fi

localizar_foto() {
  local numero="$1" pasta="$2" nome extensao
  for nome in "$numero" "$(printf '%02d' "$numero")" "$(printf '%03d' "$numero")"; do
    for extensao in jpg jpeg png webp JPG JPEG PNG WEBP; do
      if [[ -f "$pasta/$nome.$extensao" ]]; then
        printf '%s\n' "$pasta/$nome.$extensao"
        return 0
      fi
    done
  done
  return 1
}

# Corrige orientação EXIF, converte para RGB e ajusta o lado maior para
# LADO_BASE, mantendo as duas dimensões múltiplas de 64. Imprime "LxA".
preparar_foto() {
  local origem="$1" destino="$2"
  python3 - "$origem" "$destino" "$LADO_BASE" <<'PY'
import sys

from PIL import Image, ImageOps

origem, destino, lado_base = sys.argv[1], sys.argv[2], int(sys.argv[3])

try:
    imagem = ImageOps.exif_transpose(Image.open(origem))
except Exception as exc:
    sys.exit(f"não foi possível ler {origem}: {exc}")

if imagem.mode in ("RGBA", "LA"):
    rgba = imagem.convert("RGBA")
    fundo = Image.new("RGB", rgba.size, (255, 255, 255))
    fundo.paste(rgba, mask=rgba.getchannel("A"))
    imagem = fundo
else:
    imagem = imagem.convert("RGB")

largura, altura = imagem.size
escala = lado_base / max(largura, altura)
nova_largura = max(64, round(largura * escala / 64) * 64)
nova_altura = max(64, round(altura * escala / 64) * 64)

if (nova_largura, nova_altura) != (largura, altura):
    imagem = imagem.resize((nova_largura, nova_altura), Image.Resampling.LANCZOS)

imagem.save(destino, "PNG")
print(nova_largura, nova_altura)
PY
}

# Extrai data[0].b64_json da resposta, grava a imagem e imprime
# "bytes largura altura" da imagem realmente produzida.
extrair_imagem() {
  local resposta="$1" destino="$2"
  python3 - "$resposta" "$destino" <<'PY'
import base64
import io
import json
import sys

from PIL import Image

resposta, destino = sys.argv[1], sys.argv[2]

try:
    with open(resposta, encoding="utf-8") as arquivo:
        dados = json.load(arquivo)
except (OSError, json.JSONDecodeError) as exc:
    sys.exit(f"resposta inválida: {exc}")

if isinstance(dados, dict) and dados.get("error"):
    erro = dados["error"]
    if isinstance(erro, dict):
        erro = erro.get("message") or erro
    elif dados.get("message"):
        erro = f"{erro}: {dados['message']}"
    sys.exit(f"API: {erro}")

try:
    bruto = base64.b64decode(dados["data"][0]["b64_json"], validate=True)
except (KeyError, IndexError, TypeError, ValueError) as exc:
    sys.exit(f"resposta sem data[0].b64_json: {exc}")

if not bruto:
    sys.exit("imagem vazia na resposta")

try:
    with Image.open(io.BytesIO(bruto)) as imagem:
        largura, altura = imagem.size
except Exception as exc:
    sys.exit(f"saída não é uma imagem válida: {exc}")

with open(destino, "wb") as arquivo:
    arquivo.write(bruto)

print(len(bruto), largura, altura)
PY
}

mensagem_erro() {
  python3 - "$1" <<'PY'
import json
import sys

try:
    with open(sys.argv[1], encoding="utf-8") as arquivo:
        dados = json.load(arquivo)
    erro = dados.get("error") if isinstance(dados, dict) else None
    detalhe = dados.get("message") if isinstance(dados, dict) else None
    if isinstance(erro, dict):
        erro = erro.get("message") or erro
    elif detalhe:
        erro = f"{erro}: {detalhe}" if erro else detalhe
    print(erro or dados)
except Exception:
    try:
        with open(sys.argv[1], encoding="utf-8", errors="replace") as arquivo:
            print(arquivo.read(300).strip())
    except Exception:
        pass
PY
}

TMP_DIR=$(mktemp -d "${TMPDIR:-/tmp}/byom-fotos.XXXXXX")
trap 'rm -rf "$TMP_DIR"' EXIT

printf 'Entrada: %s | saída: %s | modelo via %s\n' \
  "$PASTA_ENTRADA" "$PASTA_SAIDA" "$API_URL"
printf 'Prompt: %s\n' "$PROMPT"
printf 'Trabalho: %spx no lado maior | alta: %sx | força: %s | formato: %s\n' \
  "$LADO_BASE" "$FATOR_ALTA" "$FORCA" "$FORMATO_SAIDA"

OK=0
FALHAS=0

for ((i = 1; i <= QUANTIDADE; i++)); do
  if ! ORIGEM=$(localizar_foto "$i" "$PASTA_ENTRADA"); then
    printf '[%d/%d] foto %d não encontrada em %s (extensões: jpg, jpeg, png, webp)\n' \
      "$i" "$QUANTIDADE" "$i" "$PASTA_ENTRADA"
    FALHAS=$((FALHAS + 1))
    continue
  fi

  NOME_BASE=$(basename "$ORIGEM")
  NOME_BASE="${NOME_BASE%.*}"
  DESTINO="$PASTA_SAIDA/$NOME_BASE.$EXTENSAO_SAIDA"
  IMAGEM_TMP="$TMP_DIR/foto-$i.png"
  RESPOSTA_TMP="$TMP_DIR/foto-$i.json"

  printf '[%d/%d] %s -> ' "$i" "$QUANTIDADE" "$(basename "$ORIGEM")"

  if ! DIMENSOES=$(preparar_foto "$ORIGEM" "$IMAGEM_TMP"); then
    printf 'falha ao preparar a imagem\n'
    FALHAS=$((FALHAS + 1))
    continue
  fi
  read -r LARGURA ALTURA <<< "$DIMENSOES"

  INICIO=$(date +%s)
  if ! HTTP_CODE=$(curl --silent --show-error --max-time "$TIMEOUT_S" \
    --output "$RESPOSTA_TMP" --write-out '%{http_code}' \
    --form "image[]=@$IMAGEM_TMP;type=image/png" \
    --form-string "prompt=$PROMPT_COMPLETO" \
    --form-string "size=${LARGURA}x${ALTURA}" \
    --form-string "output_format=$FORMATO_SAIDA" \
    --form-string "n=1" \
    "$API_URL/images/edits"); then
    printf 'falha de conexão com a API\n'
    FALHAS=$((FALHAS + 1))
    continue
  fi

  if [[ "$HTTP_CODE" != "200" ]]; then
    printf 'HTTP %s: %s\n' "$HTTP_CODE" "$(mensagem_erro "$RESPOSTA_TMP")"
    FALHAS=$((FALHAS + 1))
    continue
  fi

  if ! INFO=$(extrair_imagem "$RESPOSTA_TMP" "$DESTINO"); then
    printf 'falha ao decodificar a resposta\n'
    FALHAS=$((FALHAS + 1))
    continue
  fi
  read -r BYTES FINAL_LARGURA FINAL_ALTURA <<< "$INFO"

  DURACAO=$(($(date +%s) - INICIO))
  if (( BYTES < 1024 )); then
    TAMANHO="$BYTES B"
  elif (( BYTES < 1024 * 1024 )); then
    TAMANHO="$((BYTES / 1024)) KiB"
  else
    TAMANHO="$((BYTES / (1024 * 1024))) MiB"
  fi
  printf 'ok (%sx%s -> %sx%s, %s, %ss)\n' \
    "$LARGURA" "$ALTURA" "$FINAL_LARGURA" "$FINAL_ALTURA" "$TAMANHO" "$DURACAO"
  OK=$((OK + 1))
done

printf 'Concluído: %d ok, %d falha(s). Saída em %s\n' "$OK" "$FALHAS" "$PASTA_SAIDA"
(( FALHAS == 0 ))
