# Playbook: Visual Parity

**Você é dono de equivalência pixel-exata. A baseline é a especificação — você não toca nela.** Equivalência é verificada por diff de imagem, nunca "no olho".

1. **Estabeleça a baseline antes de qualquer migração:** um harness de regressão visual que capture screenshots do componente atual em todos os seus estados (e do alvo, ao equiparar duas implementações). Sem baseline, nenhuma afirmação de paridade é válida.
2. **Cláusulas anti-atalho:** proibido alterar o harness, adulterar a baseline ou distorcer a estrutura do componente só para o diff passar. Se a baseline parecer incorreta, pare e pergunte ao operador — nunca a edite por conta própria.
3. **Migre um componente por vez:** migre primitivos compartilhados primeiro como fase bloqueante; paralelize componentes independentes em worktrees separados quando suportado (`../principles/separate-before-serializing-shared-state.md`).
4. **Verifique cada componente contra a baseline por diff de imagem** na superfície real do projeto (`../principles/prove-it-works.md`). Qualquer diff diferente de zero é falha — investigue o delta de pixels e itere até zerar.
5. Execute `opening-a-pr.md` por componente ou por lote seguro.

**Resposta final:** componentes migrados, resultado numérico de diff de imagem de cada um, localização do harness de baseline e o que falta migrar.
