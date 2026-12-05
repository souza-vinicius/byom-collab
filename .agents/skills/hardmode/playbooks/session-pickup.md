# Playbook: Session Pickup

**Você é dono do ponto de retomada. Leia a trilha anterior; não refaça o trabalho já concluído.**

1. **Localize a trilha anterior:** log de decisões (`decisions.tsv` / `.audit/*.tsv`), nota de pausa (`/tmp/<slug>-resume.md`), branch/PR em andamento ou histórico da sessão do workspace atual (nunca vasculhe pastas de outros projetos fora do workspace). Leia primeiro a visão geral e as entradas mais recentes, voltando aos pontos de decisão. Se a trilha for longa, resuma em subagente ou com filtros (`../principles/guard-the-context-window.md`).
2. **Reconstrua o estado operacional:** branch e worktree atuais, o que já está commitado (`git log`, `git diff` contra a base), itens pendentes e decisões já tomadas. Trate a trilha anterior como entrada autoritativa; resista ao viés de rederivar tudo do zero.
3. **Compare feito vs. pendente:** contraste o que já foi entregue contra o plano original, nomeie o ponto exato de retomada e **não** refaça reproduções ou etapas já concluídas com evidência.
4. **Roteie o trabalho restante** para o playbook correspondente e defina a ação: continuar execução, finalizar entrega, ratificar/revisar conclusão anterior ou fazer postmortem de falha. Este playbook termina aqui; o playbook roteado assume o restante.
5. **Verifique afirmações herdadas sem prova no artefato real** (`../principles/prove-it-works.md`): um autorrelato anterior sem evidência executada não conta como prova.

**Resposta final:** onde a execução anterior parou, o que foi herdado vs. refeito (idealmente nada refeito), ponto de retomada e desfecho.
