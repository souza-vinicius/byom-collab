# Swarm

**Quando aplicar:** Para distribuir N workers em paralelo cobrindo fatias independentes, corridas de solução, baterias de checagem ou exploração ampla, retornando um único relatório consolidado.

Abra o checklist com uma entrada por fase (`Frame`, `Fan out`, `Aggregate`, `Report`) antes de lançar qualquer worker.

## Fase A: Frame

1. Declare o predicado de pronto e o artefato ou relatório consolidado que o swarm deve retornar.
2. Escolha o formato: particionar em fatias independentes, correr N workers com o mesmo brief, ou combinar ambos. Em corridas ou formato misto, declare antes de iniciar a regra de seleção: `first pass`, `rank all` ou `best-of`.
3. Escolha o papel de modelo (`worker-rápido` por padrão para checagens/varreduras, ou `principal` para raciocínio complexo; em corridas de modelos, declare o modelo de cada braço antes).
4. Dê a cada worker que escreve arquivos seu próprio caminho/worktree isolado (`../principles/separate-before-serializing-shared-state.md`). Quando os workers verificarem ou medirem commits, cada brief deve nomear os SHAs exatos; em medições, nomeie também o método (número de amostras, definição de amostra, ordem) e exija que o worker devolva ambos no relatório.

## Fase B: Fan out

- **Com subagentes:** Lance todos os N workers em paralelo, com linha 1 apontando para `worker.md`. Cada brief deve ser autossuficiente: objetivo, escopo, fatia exata ou braço da corrida, como verificar e formato de resposta.
- **Degradação graciosa (single-agent):** Processe as fatias sequencialmente aplicando o mesmo contrato de relatório estruturado por fatia, sem misturar escopos.

Os relatórios de cada worker usam status `PASS`, `ISSUES` ou `BLOCKED` com evidência executada. Um worker que comprova defeitos reporta `ISSUES` e lista **todos** os defeitos que conseguiu provar, não apenas o primeiro.

Se um worker falhar ou cair, prossiga com N-1 e registre a lacuna.

## Fase C: Aggregate

Leia os resultados finais:
- Descarte qualquer resultado que omita os SHAs ou o método exigidos pelo brief e reexecute esse worker uma vez. Após uma segunda falha, registre como lacuna (`gap`). Uma lacuna **nunca** conta como `PASS`.
- Em cobertura, toda fatia obrigatória precisa de resultado.
- Em corrida, aplique exatamente a regra declarada na Fase A (`first pass`, `rank all` ou `best-of`).
- Nunca cole dumps brutos dos workers na resposta final (`../principles/guard-the-context-window.md`).

## Fase D: Report

Retorne um único relatório consolidado com: tabela de resultados por fatia/braço, resumo de cada problema comprovado em uma linha, lacunas ou desistências e a regra de seleção usada (quando aplicável).
