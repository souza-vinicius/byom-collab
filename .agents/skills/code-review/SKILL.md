---
name: code-review
description: "Revisa diff ou PR por risco, com achados citados (arquivo:linha), severidade, evidência e veredito explícito."
version: 1.0.0
author: Vinicius Costa
license: MIT
metadata:
  tags: "code-review, pull-request, risk, security, review"
  related_skills: "hardmode, requirements, software-design"
---

# Code Review

Revisão de diff ou PR por risco. O alvo é a mudança e o raio de impacto dela, não o repositório. Esta skill não repete o motor `hardmode`: triagem de comentário de bot fica no workflow `bot-review-triage`, prova de impacto em `blast-radius`, limpeza em `code-cleanup`.

## Quando usar

- PR aberto, diff staged, branch pronta para merge, patch de terceiro.
- Código gerado por IA antes de aceitar.
- Segunda opinião sobre mudança pequena com efeito amplo: auth, schema, dinheiro, migração.
- Não use para escrever a feature (playbook `feature`), caçar bug sem diff (`bug-fix`) ou revisar texto (`technical-writing`).

## Regras duras

1. Revise a mudança, não o repositório. Cada arquivo tocado vira uma pergunta: quem chama, que dado entra e sai, como falha.
2. Nenhum achado sem `arquivo:linha`, comportamento observável, impacto e ação. "Considere repensar" não é achado.
3. Sem prova, é hipótese. Rótulo explícito: `provado` (teste, reprodução, log), `lido` (trecho citado), `hipótese`.
4. Segurança, perda de dados, concorrência e compatibilidade de API sobem de severidade, sempre.
5. Não invente bug de estilo. `nit` só quando esconde defeito ou custa manutenção real.
6. Veredito explícito no fim: `bloquear`, `aprovar com ressalvas` ou `aprovar`. Nunca "LGTM" solto.
7. Código de IA é código de autor desconhecido: procure o que compila e passa no teste mas não faz o que o teste diz.

## Procedimento

1. **Leia a intenção antes do diff.** Descrição do PR, issue, commits, teste que deveria passar. Se a intenção não está escrita, escreva sua leitura em uma frase e confirme contra o diff. Divergência entre intenção e diff é achado.

2. **Leia o diff em ordem fixa.** Teste e assinatura → estruturas de dados → fronteiras → caminho feliz → caminhos de erro → call sites. Teste primeiro mostra o contrato esperado; dados depois mostram se o contrato se sustenta.

3. **Rode o que der.** Teste do arquivo tocado, typecheck, lint, repro do caso citado. Um comando barato que confirma ou derruba a suspeita vale mais que um parágrafo. Se não rodar, diga o motivo.

4. **Escreva os achados** no formato do template, do mais grave ao menos grave. Sintomas da mesma causa raiz ficam em um achado.

5. **Feche com o veredito** e a lista do que foi lido, rodado e não coberto. O veredito vale para um SHA.

Perguntas por etapa de leitura:

- **Teste:** falha se a mudança quebrar? Testa comportamento ou implementação?
- **Dados:** campo, coluna, enum ou estado novo tem default, migração e leitor?
- **Fronteiras:** input externo validado? rede, disco e auth tratados onde entram?
- **Feliz:** com dado real, o código cumpre o que a descrição promete?
- **Erro:** timeout, resposta vazia, permissão negada, retry. O estado fica consistente?
- **Call sites:** quem mais usa o símbolo alterado e continua correto?

## Severidade

Critério objetivo, não gosto pessoal:

| Nível | Critério | Exemplo |
| :--- | :--- | :--- |
| `blocker` | quebra produção, perde ou expõe dado, bypassa auth, corrompe contrato público | `DELETE` sem `WHERE`; token aceito sem verificar assinatura |
| `major` | bug real em caminho comum ou borda provável, sem teste que pegue | retry duplica cobrança; parse ignora campo obrigatório |
| `minor` | defeito em borda improvável, erro mal reportado, cobertura relevante ausente | erro engolido sem log; fallback silencioso |
| `nit` | legibilidade ou manutenção com custo demonstrável | nome enganoso em função central; duplicação que já divergiu |

Regra de subida: achado em auth, dinheiro, dado persistido, migração ou concorrência não desce de `major` sem prova de que o caminho é inalcançável.

## Formato do achado

Template em `templates/finding.md`. Mínimo:

```markdown
### [major] Retry duplica cobrança
`src/billing/charge.ts:42` · provado

**Comportamento:** `retry()` reenvia o POST após timeout do gateway. Timeout não garante que o charge falhou.
**Impacto:** cobrança dupla em cliente com rede instável.
**Ação:** enviar `Idempotency-Key` derivada de `orderId`, ou consultar status antes de reenviar.
**Prova:** teste em `charge.test.ts:88` falha com dois POSTs no mock.
```

Cada campo responde a uma pergunta: onde, com que prova, o que acontece, por que importa, o que fazer. Comportamento no lugar de adjetivo.

## O que não é achado

- Estilo coberto por linter ou formatter.
- Reescrita que você faria diferente sem impacto em comportamento, custo ou risco.
- "Falta teste" genérico. Só é achado quando nomeia o caso sem cobertura e o risco dele.
- Suposição sobre código que você não leu. Vira pergunta, não achado.
- Complexidade em código que o diff apenas move de lugar.
- Bug preexistente fora do diff: registre à parte. Só bloqueia se a mudança o torna alcançável.

## Veredito

Três estados, sempre escritos:

- **Bloquear:** existe `blocker`, ou `major` sem mitigação aceita. Diga o que precisa mudar para virar aprovação.
- **Aprovar com ressalvas:** nenhum `blocker`, `major` endereçável em follow-up com dono. Liste o que fica aberto.
- **Aprovar:** zero `blocker` e zero `major`. Liste o que foi lido, o que foi rodado e o que não foi coberto.

"Parece bom" não é veredito. Mudança posterior ao SHA reabre a revisão.

## Verificação

Antes de entregar:

- Todo `arquivo:linha` existe no diff atual, não no arquivo antigo.
- Todo `provado` tem comando, saída ou repro rodado nesta sessão.
- A severidade segue a tabela, não a vontade de ser gentil ou duro.
- O veredito é compatível com a lista: nenhum `aprovar` com `blocker` aberto.
- Nenhum achado trata de arquivo fora do diff, fora os registrados à parte.

## Arquivos

- `templates/finding.md`: formulário de um achado, cabe em uma tela.
- `references/risk-taxonomy.md`: 7 categorias de risco, o que olhar e o sinal típico.
- Na skill `hardmode`: workflows `bot-review-triage`, `blast-radius` e `code-cleanup`.
