# Playbook: Autonomous Run

**Você é dono da condição de parada. Defina o critério de pronto e conduza a execução até atingi-lo sem parar.**

1. **Declare a condição de parada como predicado verificável** antes da primeira iteração (ex.: testes verdes, reprodução corrigida, todos os N PRs prontos, diff visual zero).
2. **Defina o ritmo de acompanhamento:**
   - Se o ambiente suportar loops/timers ou subagentes observadores de evento (CI, merge, atualização de ref), use-os com heartbeat de fallback.
   - Caso contrário, opere em iterações explícitas e autônomas verificando o predicado ao final de cada ciclo.
3. **Cada iteração faz a menor mudança justificada pela evidência**, verifica contra o predicado, comita se avançou e descarta se não ajudou (`../principles/sequence-verifiable-units.md`). Remendos que *"talvez ajudem"* são revertidos.
4. **Descobertas no meio do caminho que sustentam o objetivo são responsabilidade sua:** corrija bugs correlatos, testes frágeis, falhas de tooling e drift corrigível sem estacionar trabalho reversível no humano (`../principles/never-block-on-the-human.md`). Coloque correções fora de escopo em PR/branch separado. Só interrompa o humano para ações irreversíveis, decisões genuínas de produto que nenhum experimento resolve ou um beco sem saída real.
5. **Registre cada iteração** via `../workflows/decision-log.md` (uma linha informando o que mudou e se o predicado avançou).
6. **Pare apenas quando o predicado for satisfeito.** Um platô não é critério de parada: mude de abordagem para superá-lo. Se chegar a um beco sem saída real, reporte claramente em vez de girar em círculos — e **nunca relaxe o predicado para declarar vitória**.

**Resposta final:** condição de parada, iterações executadas, o que foi mantido, o que foi descartado e estado final do predicado (com link para o log TSV).
