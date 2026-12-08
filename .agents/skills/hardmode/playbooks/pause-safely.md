# Playbook: Pause Safely

**Você é dono de uma parada limpa. Deixe um checkpoint do qual um agente em *cold-start* consiga retomar sem perder nada.** Acionado apenas por pedido explícito de pausa (em pedidos *"continue"* ou *"não pare"*, nunca pause).

1. **Pare em uma fronteira segura:** conclua o passo atômico atual ou reverta-o completamente. Não inicie nada novo e encerre eventuais subagentes em aberto.
2. **Nenhuma ação irreversível para pausar:** não abra PR novo nem faça push (salvo se o PR já estava aberto e publicado).
3. **Torne o trabalho durável em disco:** comite edições não commitadas como um único commit claro `wip: <resumo>` na branch atual para não perder trabalho. Se a árvore estiver quebrada, declare isso em uma linha no corpo do commit.
4. **Escreva a nota de retomada fora do contexto:** salve em arquivo (ex.: `/tmp/<slug>-resume.md`) contendo: objetivo, o que estava em andamento, progresso e o que já foi verificado, estado atual do git, próximos passos, arquivos-chave e armadilhas. Se já existir um log de `../workflows/decision-log.md`, aponte para ele em vez de duplicá-lo.

**Resposta final:** ponto atual do fluxo, o que está persistido em disco vs. pendente (apenas caminhos, sem dumps de diff), commits criados e se a árvore está limpa, e a primeira ação exata para a retomada.
