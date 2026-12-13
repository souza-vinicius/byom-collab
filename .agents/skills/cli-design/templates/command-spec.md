# Spec de comando: `<tool> <cmd>`

Preencha antes de escrever código. O que não estiver aqui não entra no parser.

## Nome

- Binário: `<tool>`
- Subcomando: `<cmd>`
- Grupo e gramática: noun-verb / verb-noun (circule um)

## Sinopse

Uma frase, no formato `<tool> <cmd> <objeto> [flags]`, dizendo o efeito no estado final.

```
<tool> <cmd> <objeto> [flags]
```

## Argumentos

| Nome | Obrigatório | Tipo | Descrição | Exemplo |
| :--- | :--- | :--- | :--- | :--- |
| `<objeto>` | sim | string | recurso alvo | `api-prod` |

## Flags

| Flag | Tipo | Default | Env | Descrição |
| :--- | :--- | :--- | :--- | :--- |
| `--env` | enum(`dev`,`prod`) | `dev` | `TOOL_ENV` | ambiente alvo |
| `--json` | bool | `false` | | saída de máquina |
| `--yes` | bool | `false` | | confirma sem prompt |
| `--dry-run` | bool | `false` | | mostra plano, não aplica |

Regras: toda flag tem default documentado; flag sem uso no comando é removida; combinação inválida é erro de uso.

## Saída

Humano (stdout, default):

```
<linha de resultado com o alvo e o efeito>
```

Máquina (`--json`, stdout, objeto único):

```json
{
  "ok": true,
  "data": {
    "target": "api-prod",
    "changed": true
  }
}
```

Erro (`--json`): `{"ok": false, "error": {"code": "not_found", "message": "..."}}`. Diagnóstico e progresso: somente stderr.

## Códigos de saída

| Código | Quando |
| :--- | :--- |
| 0 | sucesso, incluindo `--help` |
| 1 | erro genérico de execução |
| 2 | uso inválido |
| 3 | alvo não encontrado |
| 4 | conflito de estado |

## Exemplos

```
<tool> <cmd> api-prod --env prod
<tool> <cmd> api-prod --json | jq .data.changed
<tool> <cmd> api-prod --yes --dry-run
```

## Notas

- Idempotente: sim / não. Repetir o comando com o mesmo alvo resulta em:
- Destrutivo: sim / não. Confirmação exige TTY ou `--yes`.
- Mudança incompatível em relação à versão anterior:
