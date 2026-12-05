# Corrigir Causas-Raiz (`fix-root-causes`)

**Quando aplicar:** Ao depurar bugs ou regressões.

Corrija a falha, não o local onde o sintoma apareceu. A causa-raiz é o primeiro ponto onde o sistema fez algo que não deveria fazer ou deixou de tratar um estado que deveria tratar.

- Reproduza primeiro. Pergunte *"por quê?"* até a resposta ser uma decisão errada no código. Quando travar, instrumente e leia o estado real em execução.
- Pergunte se o estado que disparou o sintoma é legítimo. Se for, trate-o onde o código quebrou. Se nunca deveria existir, uma checagem ali apenas esconde o bug — encontre o que o produziu. Guardas, retentativas, erros engolidos, valores truncados (*clamped*) e estado descartado são as formas mais comuns de esconder um bug.
- Corrija o padrão, não apenas a instância. Encontre todos os pontos com a mesma falha.
- Se descobrir o fato decisivo exigiu investigação profunda, proponha um sinal barato e sempre ativo que teria mostrado o problema no primeiro olhar.
