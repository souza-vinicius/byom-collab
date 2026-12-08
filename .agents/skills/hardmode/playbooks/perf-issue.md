# Playbook: Perf Issue

**Você é dono da história de medição. Planeje, revise e verifique os números.** Amarre toda otimização a uma medição real; nunca otimize apenas lendo código.

1. **Capture uma baseline real** na superfície correspondente do projeto e audite tanto a baseline quanto cada número posterior com `../workflows/benchmark-checklist.md`.
2. **Rastreie o código para fundamentar hipóteses.** Nunca afirme um teto de performance sem medir primeiro. Aplique os mantras de performance na ordem (do mais barato/efetivo ao mais caro) e pare assim que atingir o alvo:
   1. **Não faça.** Elimine trabalho cujo resultado ninguém usa em vez de acelerá-lo.
   2. **Faça, mas não faça de novo.** (cache, memoização, reuso).
   3. **Faça menos.** (reduza volume, frequência ou escopo).
   4. **Faça depois.** (lazy, defer, sob demanda).
   5. **Faça quando ninguém está olhando.** (pré-computação, background).
   6. **Faça concorrentemente.** (paralelismo seguro).
   7. **Faça mais barato.** (algoritmo melhor, menos alocações, estrutura de dados adequada).
3. **Planeje o fix a partir do trace:** se cruzar fronteira de função/módulo, rode `../workflows/architect.md` primeiro. Implemente (delegando ao papel `principal` quando suportado), revise o diff e capture o trace pós-fix (`../principles/sequence-verifiable-units.md`).
4. **Compare os artefatos** objetivamente (antes vs. depois). *"Inconclusivo"* ou medição na superfície errada não é aprovação — sinalize.
5. **Cite a medição no PR** (um número principal no corpo; detalhes, rodadas e profile em artefato linkado).
6. Execute `opening-a-pr.md`.

Para melhoria sustentada e iterativa contra uma métrica alvo (várias rodadas de hipótese), use `hillclimb.md`.

**Resposta final:** número baseline, número pós-fix, delta, gargalo limitante e caminho dos artefatos.
