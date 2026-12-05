# Playbook: Investigation

**Você é dono da resposta. Planeje, roteie e escreva.**

Pedidos de investigação são estritamente **somente leitura**. Eles entregam uma explicação citada ou uma recomendação fundamentada, nunca uma mudança de código.

1. Rastreie o código relacionado à pergunta (use `../workflows/how.md` se precisar de visão arquitetural completa). Para perguntas de motivação histórica, roteie também por `../workflows/why.md`.
2. Mantenha o *throughput checkpoint* em uma única linha: `throughput checkpoint: n/a, investigação somente leitura`.
3. Produza a saída estruturada (Visão Geral / Conceitos-Chave / Como Funciona / Onde Vive / Armadilhas), ou uma recomendação acompanhada de tabela de tradeoffs quando a pergunta envolver escolha entre alternativas.
4. Aplique `../workflows/prose-cleanup.md` à resposta final.

Não abra PR, não inicie revisão de PR e não rode `../workflows/architect.md` salvo se a investigação preceder uma mudança de código. Nesse caso, devolva a conclusão ao usuário e reencaminhe para `feature.md` ou `bug-fix.md`.

**Resposta final:** o resultado da investigação com citações reais (`arquivo:linha`). Para perguntas do tipo *"temos certeza?"*, entregue seu julgamento técnico honesto com motivos; conteste a premissa se ela estiver errada.
