# Classificação: o que apagar, converter ou manter

Uma decisão por arquivo. O grupo define a ação; a evidência define se a ação é segura. Em dúvida, trate como irredutível e escreva o motivo; deleção não é default.

## Tabela de decisão

| Grupo | Sinais | Ação | Evidência exigida |
| :--- | :--- | :--- | :--- |
| Plano morto / captura de PR | `docs/plans/**`, `plans/**`, `*.plan.md`, `PR_SUMMARY.md`, `FEATURE_SUMMARY.md`, passo a passo de implementação | Resgatar no tracker e `git rm` | Issue equivalente ou issue nova com a decisão; nenhum trabalho não entregue perdido |
| Repete código, tipo, schema ou feature | Blocos de código, assinaturas, schema copiado, walkthrough de fluxo, lista de campos | Apagar | Código/teste cobre o comportamento; doc não é a única fonte |
| Mecanizável | "sempre", "nunca", "todos", formato de nome, ordem de campos, política de import, regra de API | Converter em tipo, lint, AST, schema ou teste e apagar | Check falha no estado atual e passa depois da correção |
| Irredutível | Gosto/design/copy, armadilha não óbvia, ADR, limite externo de ops/infra | Manter, mínimo, linkado | Motivo escrito: por que nenhum check pega isso |

## 1. Planos mortos e capturas de PR

Sinais: pasta `plans`, arquivo `*-plan.md`, `implementation-plan.md`, `PR_SUMMARY.md`, `FEATURE_SUMMARY.md`, "Fase 1 / Fase 2" sem issue, checklist de implementação já concluída.

Procedimento:

1. Liste com `inventory_docs.py`; o grupo `dead_plan` já marca os padrões.
2. Para cada arquivo, extraia a decisão ou o trabalho pendente em uma frase.
3. Procure issue equivalente com `gh issue list --search "<termo>" --state all`.
4. Se não houver, crie issue com a decisão e o que falta; não copie o passo a passo.
5. `git rm` o arquivo. O histórico é o arquivo; o tracker é a fila.

Não apague plano com trabalho não entregue sem issue. "Não lembro se isso foi feito" é motivo para procurar, não para deletar.

## 2. Repete código, tipo ou schema

Sinais: blocos de código que copiam uma função, interface, enum, schema Zod/Pydantic, lista de campos, árvore de diretórios que o `tree` já mostra, explicação de como uma feature funciona por dentro.

Ação: apague. O código e os testes são donos do comportamento. Se o doc explica uma decisão que o código não expressa, isso é ADR, não documentação de feature.

Exceções:

- Contrato público que o consumidor não vê no código, como um formato de arquivo ou uma API externa. Ainda assim, o schema deve ser a fonte; o doc só aponta.
- Passo a passo de operação que não está no repositório, como rotacionar uma credencial no provedor. Isso é limite externo, grupo 4.

## 3. Mecanizável

Sinais: "sempre use X", "nunca importe Y", "todo endpoint retorna Z", "nome de arquivo em kebab-case", "campo obrigatório", "rode o teste antes do commit", "não use `any`".

Escolha o menor mecanismo que reprova de verdade:

| Regra | Mecanismo |
| :--- | :--- |
| Forma de dado, campo obrigatório, enum | Tipo, Pydantic, Zod, JSON Schema |
| Proibição de import/chamada/padrão de AST | ESLint `no-restricted-syntax`, Biome, `ast-grep`, Ruff |
| Convenção de nome, ordem, presença de arquivo | Teste de política em pytest/node:test |
| Orçamento de doc, plano rastreado, instrução proibida | `guard_docs.py` no CI |
| Comando que sempre roda | Script `make`/`pnpm` e um teste que o chama |

O check precisa falhar no estado atual. Se ele já passa, não está provando nada; reescreva ou descarte.

## 4. Irredutível

Só três famílias sobrevivem:

- **Gosto/design/copy:** tom de voz, hierarquia visual, decisão de produto que não vira lint. Exemplo: "erro de formulário fica abaixo do campo, não em toast".
- **Armadilha não óbvia ou ADR:** por que a ordem importa, por que aquele retry não pode ser removido, por que o cache é por tenant. O código mostra o quê; o ADR mostra o porquê.
- **Limite externo de ops/infra:** o que só existe fora do repositório, como quota do provedor, janela de manutenção, credencial que expira, região que não pode ser usada.

Mantenha cada um no menor arquivo possível, linkado do roteador. Um ADR tem uma decisão, contexto e consequências; não é ata de reunião. Uma armadilha tem sintoma, causa e ação.

## Roteador raiz

O `AGENTS.md`/`CLAUDE.md` não é README nem manual. É um índice de alta probabilidade:

- Comando que o agente sempre precisa rodar.
- Helper que ele sempre precisa usar.
- Arquivo de contrato que ele não pode editar sem cuidado.
- Armadilha que já quebrou produção ou teste.

Cada linha: `Se <situação>, <ação>; <arquivo/helper exato>`. Sem "boas práticas", "código limpo", "siga o padrão". Se a linha não muda a próxima ação, corte.

Orçamento: 160 linhas e 12 KB. Acima disso, mova para `docs/` e linke. O `guard_docs.py` reprova o excesso.

## Checklist por arquivo

- [ ] Grupo decidido e motivo em uma frase.
- [ ] Se `dead_plan`: issue existe ou foi criada; nenhum trabalho pendente perdido.
- [ ] Se `duplicate_code`: código/teste cobre o comportamento; nenhum contrato externo perdido.
- [ ] Se `mechanizable`: check falha antes, passa depois; commit do check antes da deleção.
- [ ] Se `irreducible`: motivo escrito; arquivo mínimo; linkado do roteador.
- [ ] Link de entrada existe; nenhum doc órfão.
- [ ] `inventory_docs.py` e `guard_docs.py` rodam verdes depois da poda.
