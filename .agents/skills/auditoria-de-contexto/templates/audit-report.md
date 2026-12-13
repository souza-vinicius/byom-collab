# Relatório de auditoria de contexto

**Commit da baseline:** `<sha>`
**Data:** `<aaaa-mm-dd>`
**Escopo:** `<AGENTS.md, CLAUDE.md, .cursor/rules, skills, docs>`
**Responsável:** `<nome>`

## Antes e depois

| Métrica | Antes | Depois | Δ |
| :--- | --: | --: | --: |
| Arquivos de doc/regra | `<n>` | `<n>` | `<n>` |
| Linhas | `<n>` | `<n>` | `<n>` |
| Bytes | `<n>` | `<n>` | `<n>` |
| Tokens estimados (bytes/4) | `<n>` | `<n>` | `<n>` |
| `AGENTS.md` linhas / bytes | `<n>` / `<n>` | `<n>` / `<n>` | `<n>` |
| Docs órfãos (0 links de entrada) | `<n>` | `<n>` | `<n>` |

## Classificação

| Grupo | Arquivos | Decisão |
| :--- | --: | :--- |
| Plano morto / captura de PR | `<n>` | `<resgatados no tracker e apagados>` |
| Repete código/tipo/schema | `<n>` | `<apagados>` |
| Mecanizável | `<n>` | `<convertidos em check e apagados>` |
| Irredutível | `<n>` | `<mantidos, com motivo>` |

## Checks aplicados antes da poda

| Regra | Mecanismo | Onde | Falhou antes? | Passa depois? |
| :--- | :--- | :--- | :--- | :--- |
| `<regra>` | `<tipo/lint/AST/teste/CI>` | `<arquivo>` | `<sim/não>` | `<sim/não>` |

## Roteador raiz

- Linhas: `<antes>` → `<depois>` (orçamento 160)
- Bytes: `<antes>` → `<depois>` (orçamento 12 KB)
- Ponteiros removidos por genéricos: `<lista>`
- Ponteiros novos, com arquivo/helper exato: `<lista>`
- Todo doc que sobreviveu está linkado? `<sim/não; liste exceções>`

## Ablação

**Tarefas:** `<1-2 tarefas reais, com check automatizado>`
**Regra pré-registrada:** manter A se `mediana(A) >= mediana(B) + <2,0>`; senão, apagar A.

| Condição | Réplicas (score) | Mediana | Checks | Juiz cego | Tokens de doc |
| :--- | :--- | --: | :--- | --: | --: |
| A completo | `<a1, a2, a3>` | `<n>` | `<x/3>` | `<n>` | `<n>` |
| B podado | `<b1, b2, b3>` | `<n>` | `<x/3>` | `<n>` | `<n>` |
| C raiz mínima | `<c1, c2, c3>` | `<n>` | `<x/3>` | `<n>` | `<n>` |

**Decisão da regra:** `<manter completo / manter podado>`
**Justificativa em uma frase:** `<...>`

## Transcrição

- Docs abertos em pelo menos uma réplica: `<lista>`
- Docs no contexto e nunca abertos: `<lista>`
- Docs sem link de entrada: `<lista>`
- O roteador aponta para todos os docs que sobreviveram? `<sim/não>`

## O que foi apagado

| Arquivo | Grupo | Evidência | Issue/tracker |
| :--- | :--- | :--- | :--- |
| `<path>` | `<grupo>` | `<teste/lint/código/issue>` | `<#id ou n/a>` |

## O que foi mantido e por quê

| Arquivo | Motivo irredutível | Onde é linkado |
| :--- | :--- | :--- |
| `<path>` | `<gosto/armadilha/ADR/ops externo>` | `<router ou doc>` |

## Modos de falha convertidos em check

| Falha observada | Check novo | Arquivo | Cobertura |
| :--- | :--- | :--- | :--- |
| `<falha>` | `<lint/teste/tipo/CI>` | `<path>` | `<caso>` |

## Riscos e pendências

- `<risco residual>`
- `<doc que ainda precisa de dono>`
- `<próxima ablação, se houver>`

## Anexos

- `inventory-before.json`
- `inventory-after.json`
- `ablation/manifest.json`
- `ablation/results.json`
- `ablation/judge-mapping.json`
