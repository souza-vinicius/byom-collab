---
name: auditoria-de-contexto
description: "Audita texto voltado a agentes, converte prosa em tipos/lints/testes e poda por ablação cega. Wrapper executável de hardmode/workflows/no-prose.md."
version: 1.1.0
author: Vinicius Costa
license: MIT
metadata:
  tags: "auditoria, contexto, no-prose, ablacao, lint"
  related_skills: "hardmode"
---

# Auditoria de contexto

O procedimento canônico mora em `hardmode/workflows/no-prose.md`, com o desenho da avaliação em `hardmode/playbooks/eval.md`. Carregue `hardmode` primeiro e leia os dois arquivos inteiros, resolvendo os caminhos contra a raiz da skill `hardmode`. Esta skill adiciona o kit executável: inventário, guard de CI, snapshots A/B/C e templates de relatório. Se houver divergência, vale o no-prose.

## Quando usar

- `AGENTS.md`, `CLAUDE.md`, regras de editor, skills ou docs de arquitetura cresceram por acúmulo.
- A mesma regra foi repetida pela segunda vez e já deveria ser lint, tipo, teste ou script.
- Há texto voltado a agentes em vários lugares e ele se contradiz, se repete ou ninguém sabe qual regra ainda morde.
- Antes de adicionar mais instrução, para não pagar duas vezes o mesmo token.
- Não use para revisar diff (`code-review`), transformar pedido vago em spec (`requirements`) ou criar o bloco vstack do `AGENTS.md` (`setup`). O motor de processo continua sendo `hardmode`.

## Regras duras

1. **O canônico é o no-prose.** Se esta skill e `hardmode/workflows/no-prose.md` divergirem, vale o no-prose. As salvaguardas abaixo são as dele.
2. **Nunca delete regra operacional ou de segurança por esboço especulativo.** Regra que impede quebra, vazamento ou ação irreversível fica, mesmo quando a ablação não consegue medi-la barato.
3. **Converta antes de deletar.** Regra verificável vira tipo, lint, AST, teste ou check de CI antes de a frase sair. Deleção sem substituto só vale para texto que a ablação aprovou.
4. **Pare quando nada sobrar para podar.** Se nenhuma prosa além do executável sobreviver, reporte e pare. Não force uma fase de ablação sem candidato.
5. **Quatro grupos, uma decisão por arquivo.** Plano morto/captura de PR: resgatar no tracker e apagar. Repete código/tipo/schema: apagar. Mecanizável: virar check e apagar. Irredutível: gosto/design/copy, armadilha não óbvia/ADR ou limite externo de ops/infra.
6. **Arquivo raiz é roteador, não enciclopédia.** Cada linha aponta para regra exata, helper, arquivo ou armadilha por nome. "Siga as boas práticas" não é ponteiro.
7. **Ablação é cega e pré-registrada.** A/B/C, 3 réplicas frescas, snapshots sem `.git`, juiz de outra família que não vê os rótulos. Sem regra de poda escrita antes, o resultado não conta.
8. **Modo de falha recorrente vira check, nunca parágrafo novo.** Se o agente errou duas vezes, a resposta é teste, lint ou tipo.
9. **Relatório antes/depois é a entrega.** LOC, arquivos, bytes, tokens estimados, scorecard, docs abertos e não abertos, decisão da regra de poda.

## Procedimento

### 0. Congele a baseline

```bash
git status --short
git rev-parse HEAD
```

Registre o commit e o estado sujo. Sem baseline, o "depois" é opinião.

### 1. Inventarie e classifique

Copie `scripts/` desta skill para `.context-audit/scripts/` no projeto. Rode:

```bash
python .context-audit/scripts/inventory_docs.py --root . --text --json .context-audit/inventory.json
```

O JSON traz bytes, linhas, mtime, links de entrada, blocos de código e grupo sugerido. O grupo é heurística: confirme com `references/classification.md`, arquivo por arquivo. Não aceite `manual_review` sem olhar.

### 2. Resgate planos antes de apagar

Liste `dead_plan` e procure trabalho não entregue:

```bash
gh issue list --search "<tema do plano>" --state all
```

Se não houver issue equivalente, crie uma com a decisão que restou, não com o passo a passo. Só então `git rm` o plano. O histórico preserva o texto; o tracker preserva a intenção.

### 3. Aplique os checks primeiro

Para cada regra mecanizável, escolha o menor mecanismo que reprova de verdade:

- **Tipo/schema:** TypeScript, Pydantic, Zod, JSON Schema, `tsc --noEmit`.
- **Lint/AST:** ESLint `no-restricted-syntax`, Biome, Ruff, `ast-grep`, `grep` de CI.
- **Teste de política:** pytest ou `node:test` que lê o arquivo e falha se a regra sumir.
- **CI:** `guard_docs.py` para plano/captura e orçamento da raiz.

Rode o check contra o estado atual. Ele precisa falhar por um motivo real antes de você apagar a prosa. Corrija as violações, commit os checks, só então pode podar.

### 4. Pode em ordem

1. `git rm` planos, capturas de PR e resumos de feature.
2. Apague docs que repetem código, tipo, schema ou fluxo de feature.
3. Apague prosa já substituída por check, depois que o check estiver verde.
4. Preserve só o irredutível, com motivo escrito no relatório.
5. Atualize imports, links e o índice. Link quebrado é regressão.

### 5. Reduza a raiz a um roteador

Reescreva `AGENTS.md`/`CLAUDE.md` com orçamento de 160 linhas e 12 KB. Cada linha deve dizer **o que**, **onde** e **quando**:

- Ruim: "Cuide da segurança."
- Bom: "Se mexer em `src/auth/session.ts`, rode `pnpm test:auth`; sessão sem `rotate()` é bug de fixação."

Inclua só ponteiros de alta probabilidade: comando que sempre roda, helper que sempre se usa, armadilha que já custou caro. Vocabulário e regras de domínio vão para um doc linkado.

### 6. Freie o crescimento

Copie `scripts/guard_docs.py` para o CI e rode:

```bash
python .context-audit/scripts/guard_docs.py --root . --check-phrases
```

O check reprova `docs/plans/**`, `plans/**`, `*.plan.md`, `PR_SUMMARY.md`, `FEATURE_SUMMARY.md` e raiz acima do orçamento. Ele é estreito de propósito: não julga prosa, só impede os dois modos de falha que voltam.

### 7. Rode a ablação cega

Use `scripts/context_ablation.py` e `templates/ablation-config.json`. Prepare:

- **A:** docs completos.
- **B:** docs podados, só domínio.
- **C:** raiz mínima.

O script copia o repo sem `.git`, remove os docs fora da condição, sanitiza SHA/branch, roda o comando de avaliação 3 vezes por condição e cria `judge-bundle/` com rótulos `candidate-XX`. O mapa fica em `judge-mapping.json`, fora do bundle.

Pré-registre no config: manter A se `mediana(A) >= mediana(B) + 2`; senão, A morre. O juiz de outra família vê apenas diffs/artefatos e a rubrica, nunca A/B/C. Depois, audite as transcrições: quais docs foram abertos, quais ficaram no contexto sem uso. Doc não aberto em nenhuma réplica é candidato a peso morto ou link quebrado.

### 8. Relate e feche

Use `templates/audit-report.md`. Anexe o `inventory.json` antes/depois, o `results.json`, o `judge-bundle` e a decisão. Todo modo de falha que apareceu na ablação vira check na mesma entrega; não abra uma seção de "lições" em prosa.

## Verificação

```bash
python .context-audit/scripts/inventory_docs.py --root . --fail-on-plans
python .context-audit/scripts/guard_docs.py --root . --check-phrases
pnpm test && pnpm lint && pnpm typecheck   # ou o equivalente do repo
python .context-audit/scripts/context_ablation.py --config .context-audit/ablation.json --dry-run
```

Sucesso é: zero plano rastreado, raiz dentro do orçamento, checks verdes, snapshots A/B/C diferindo só nos docs e `judge-mapping.json` fora do bundle. Se o juiz viu o rótulo, a ablação não vale.

## Arquivos

- `references/classification.md`: tabela dos quatro grupos, sinais e critérios de deleção.
- `references/ablation.md`: protocolo A/B/C, rubrica, regra de poda, auditoria de transcrição e confundidores.
- `templates/audit-report.md`: relatório antes/depois.
- `templates/ablation-config.json`: config mínima da ablação.
- `scripts/inventory_docs.py`: inventário e classificação heurística.
- `scripts/guard_docs.py`: CI contra planos e raiz inflada.
- `scripts/context_ablation.py`: snapshots, réplicas, score e bundle cego.
