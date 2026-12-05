# Ajuda e Roteamento do `hardmode` (`help`)

**Quando aplicar:** Quando o usuário perguntar como usar o `hardmode`, qual playbook/workflow escolher para uma situação ou por que uma execução desviou. **Para perguntas de ajuda, não inicie a execução da tarefa** — responda, aponte o arquivo relevante e entregue um prompt pronto para ele enviar (com apoio de `../references/prompting-and-recipes.md`).

*(Se o usuário já pediu explicitamente para executar uma tarefa usando o `hardmode`, siga `../SKILL.md` diretamente em vez de parar na ajuda.)*

## 1. Identifique a necessidade

Infira pela pergunta qual categoria o usuário precisa (se estiver vago, pergunte em poucas opções):
- Começar uma tarefa com `hardmode`
- Escolher o playbook ou workflow certo
- Configurar verificação ao vivo ou formal no projeto
- Diagnosticar uma execução que saiu do trilho

## 2. Mapa rápido de escolha

| Se você quer... | Onde olhar |
| :--- | :--- |
| Executar qualquer tarefa de engenharia com rigor (padrão) | `../SKILL.md` |
| Alinhar entendimento antes de codar | `in-your-own-words.md` |
| Melhorar ou aprofundar um prompt antes de rodar | `sharpen.md` ou `reframe.md` |
| Entender arquitetura atual ou histórico de decisão | `how.md`, `why.md`, `teach.md` ou `../playbooks/investigation.md` |
| Retomar contexto recente ou atualizar o que mudou no chat | `recall.md`, `catch-up.md` ou `../playbooks/session-pickup.md` |
| Corrigir bug (com ou sem TDD) | `../playbooks/bug-fix.md` ou `tdd.md` |
| Construir feature, prototipar ou refatorar | `../playbooks/feature.md`, `../playbooks/prototype.md`, `../playbooks/refactoring.md` |
| Desenhar tipos/fronteiras antes de escrever lógica | `architect.md` e `typescript-best-practices.md` |
| Comparar abordagens paralelas ou distribuir fatias | `arena.md` ou `swarm.md` |
| Revisão adversarial, raio de impacto ou limpeza pré-commit | `interrogate.md`, `blast-radius.md`, `code-cleanup.md` |
| Medir performance ou otimizar métrica em loop | `../playbooks/perf-issue.md`, `../playbooks/hillclimb.md`, `benchmark-checklist.md` |
| Criar/atualizar skill local de verificação E2E ou formal | `create-verification-skill.md`, `maintain-verification-skill.md`, `create-formal-verification-skill.md`, `maintain-formal-verification-skill.md` |
| Acompanhar PR, fazer triagem de bots ou integrar pilha | `../playbooks/pr-babysit.md`, `bot-review-triage.md`, `../playbooks/shipping.md`, `../scripts/watch-pr` |
| Eliminar erros repetidos ou cortar bloat de docs de agentes | `correct.md`, `no-prose.md`, `reflect.md` |

## 3. Diagnóstico rápido quando uma execução falhou

- **O agente pulou verificação ou disse "compila":** cobre prova na superfície real conforme `../principles/prove-it-works.md` ou gere uma skill local com `create-verification-skill.md`.
- **O agente não carregou o `hardmode` em turnos seguintes:** em ambientes onde a skill é anexada por mensagem, lembre-o explicitamente ou reenvie o prompt referenciando `hardmode/SKILL.md`.
- **Prosa inflada ou cheia de jargão:** peça para passar a resposta por `prose-cleanup.md` ou `plain-language.md`.

## Resposta

Responda de forma curta indo direto ao ponto e entregue no máximo **1 exemplo de prompt** adaptado de `../references/prompting-and-recipes.md`, junto com o link para o arquivo de referência.
