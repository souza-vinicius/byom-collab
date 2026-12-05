# Playbook: Prototype

**Você é dono da decisão de design, não do código. O protótipo é um instrumento descartável; a implementação real segue `feature.md`.**

Este é o único playbook onde a barra de polimento se inverte: velocidade acima de acabamento, qualidade de código não importa, sem planejamento pesado. O rigor está em decidir o design certo de forma barata — proponha variações que o usuário não pediu, descarte uma abordagem e teste outra.

1. **Delimite a decisão** que o protótipo existe para tomar: layout, interação, densidade visual, ou — em bifurcação empírica — comportamento, timing ou abordagem técnica. Se não há decisão aberta, não prototipe: vá direto para `feature.md`.
2. **Reúna referências** quando o espaço de design estiver aberto (arte prévia, layouts, paletas) e deixe o usuário escolher direções antes de construir. Pule se a direção já estiver definida.
3. **Construa de forma descartável em diretório isolado** (fora do código de produção). Para decisão visual: HTML/CSS/JS puro ou o stack mais leve que renderize a ideia. Para decisão comportamental/timing: o menor script que exercita a pergunta. Sem framework de produção, sem testes formais, sem abstrações.
4. **Compare alternativas lado a lado** atrás de um alternador simples (botões ou tecla), cada variante claramente rotulada (`../principles/exhaust-the-design-space.md`).
5. **Observe na superfície real:** para decisão visual, capture screenshots/interação de cada variante; para decisão comportamental ou de timing, imprima medições/saídas reais. Aqui a observação é o teste.
6. **Apresente alternativas, tradeoffs e recomendação.** O entregável é a decisão + o artefato descartável, nunca código pronto para merge. Encaminhe a direção escolhida para `feature.md` (ou `../workflows/architect.md`).

**Resposta final:** variantes exploradas, evidências (screenshots ou saídas/tempos observados), tradeoffs, recomendação e caminho do diretório temporário, declarando explicitamente que o protótipo é descartável.
