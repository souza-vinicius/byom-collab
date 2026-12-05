# Arena

**Quando aplicar:** Quando uma única tentativa em um artefato não trivial pode travar a solução no formato errado e vale gerar N candidatos concorrentes, escolher a melhor base e enxertar as melhores ideias dos demais.

Abra o checklist com uma entrada por fase (`Frame`, `Fan out`, `Cross-judge`, `Pick`, `Graft`, `Verify`) antes de iniciar.

## Fase A: Frame

Todos os candidatos recebem o mesmo prompt — o prompt é o contrato.

1. Declare qual artefato cada candidato deve produzir.
2. Derive a rubrica: 3 a 6 critérios objetivos e avaliáveis de sucesso para *esta* tarefa. A rubrica é ferramenta de avaliação na Fase D; os candidatos veem apenas a tarefa.
3. Defina o `painel-diverso` (2 a 3 candidatos):
   - Se o ambiente suportar múltiplos modelos/fornecedores em subagentes, distribua os candidatos entre modelos distintos.
   - Se o ambiente suportar apenas um modelo, execute subagentes isolados com instruções de explorar direções arquiteturais distintas.
   - **Degradação graciosa (single-agent):** Gere 2–3 propostas estruturalmente diferentes em diretórios separados antes de compará-las, sem contaminar uma proposta com a anterior.
4. Dê a cada candidato seu próprio local isolado de saída (git worktree quando possível, ou `/tmp/arena-<slug>/candidate-<n>/`), conforme `../principles/separate-before-serializing-shared-state.md`.

## Fase B: Fan out

Inicie todos os N candidatos em paralelo (quando suportado), cada um recebendo: a tarefa, o caminho do contexto compartilhado, seu próprio caminho de saída e a instrução de entregar o artefato + uma justificativa curta listando alternativas consideradas e descartadas.

Se um candidato falhar ou não produzir saída, prossiga com N-1 e registre a desistência.

## Fase C: Cross-judge

Após todos os candidatos terminarem, execute um avaliador independente (somente leitura):
- Se o ambiente suportar modelos de outro fornecedor diferente do coordenador, use-o como juiz para reduzir viés de autoavaliação.
- O juiz pontua cada candidato (identificado apenas por rótulo de caminho) em cada critério da rubrica e recomenda uma base.
- Se não for possível rodar juiz separado, registre explicitamente e siga para a Fase D com avaliação estritamente por rubrica.

## Fase D: Pick a base

Leia cada candidato de ponta a ponta antes de escolher. Pontue critério por critério contra a rubrica (nunca por "sensação geral") e compare com o veredito do juiz da Fase C.
- Concordância confirma a escolha.
- Divergência indica viés ou rubrica ambígua — leia ambas as justificativas antes de decidir.
- Prefira a base que um mantenedor futuro consegue estender mais facilmente sem quebrar invariantes. Em empate, prefira a fronteira mais limpa ou a menor API (`../principles/laziness-protocol.md`).

## Fase E: Graft

Releia cada candidato descartado buscando o que vale portar para a base (geralmente 1 ou 2 ideias fortes por candidato, não blocos inteiros). Incorpore cada enxerto manualmente seguindo `../principles/redesign-from-first-principles.md` para manter um único modelo mental coerente. Nunca cole mecanicamente.

- Se todos os candidatos convergirem para o mesmo formato, isso é forte sinal de consenso: registre e entregue sem enxertos desnecessários.
- Se divergirem radicalmente, a Fase A estava subespecificada: reformule o problema e rode novamente em vez de fazer uma média das divergências.

## Fase F: Verify

Verifique o artefato sintetizado no mundo real (`../principles/prove-it-works.md`). Se a verificação revelar um defeito que a arena deixou passar, ou a Fase A estava errada (reformule e rode de novo) ou um candidato havia previsto o problema e o enxerto foi perdido (volte à Fase E). Nunca esconda o problema.

## Saída

Um artefato sintetizado acompanhado de nota curta contendo: base escolhida e por quê, veredito do cross-judge (ou motivo de ter sido pulado), cada enxerto com seu candidato de origem, o que foi rejeitado e por quê, convergências/desistências e resultado da verificação.
