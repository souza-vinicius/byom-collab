# Playbook: Bug Fix

**Você é dono desta tarefa. Planeje, revise e verifique.** Seja científico: toda linha entregue precisa rastrear até evidência em tempo de execução. Remendos defensivos que *"talvez ajudem"* são hipóteses, não correções — nunca vão para produção. Quando a evidência refutar uma hipótese, reverta o que ela motivou. Apenas a menor mudança justificada pela evidência é entregue.

1. **Reproduza na superfície real** do projeto (CLI, app, browser, teste executável). Peça ajuda ao usuário apenas quando houver um motivo técnico concreto e declarado pelo qual o ambiente atual não alcança o alvo — e somente depois de esgotar o que é possível reproduzir localmente. Se não reproduzir direto, sintetize o gatilho, aperte condições ou instrumente até disparar.
2. **Busca binária da causa-raiz:** forme hipóteses candidatas e elimine-as até restar apenas uma (`../principles/fix-root-causes.md`). Alimente as hipóteses traçando o subsistema e consultando `../workflows/why.md` para histórico de regressões. A cada rodada, escolha o corte que elimina a maior parte do espaço restante, colete evidência em runtime e descarte. Quando o estado do programa estiver opaco, adicione instrumentação/logs e leia a execução real — nunca chute. Confirme o **mecanismo** sobrevivente com evidência antes de planejar o fix. Se duas correções sob a mesma premissa falharem, aplique `../principles/attack-the-premise.md`.
3. **Planeje o fix:** se cruzar fronteira de função/módulo, rode `../workflows/architect.md` primeiro. Implemente (delegando ao papel `principal` quando houver subagentes) com escopo preciso.
4. **Verifique na mesma superfície:** a reprodução original agora passa (`../principles/prove-it-works.md`). *"Inconclusivo"* ou superfície errada não é aprovação. Testes unitários isolados mostram comportamento de ramo, não ausência do bug.
5. **Ordene os commits** de forma que a reprodução/teste falhando venha antes do fix no histórico git (`../principles/sequence-verifiable-units.md`). Use `../workflows/tdd.md` quando houver um alvo de teste local barato; pule se o teste for caro ou frágil.
6. Execute `opening-a-pr.md`.

**Resposta final:** o que estava quebrado, causa-raiz, correção aplicada e como foi verificado — colando literalmente a saída da reprodução falhando antes e passando depois.
