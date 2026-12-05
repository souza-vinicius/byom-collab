# Ensinar Subsistema ou Mudança (`teach`)

**Quando aplicar:** Quando a pessoa quer entender de verdade o que algo é, como funciona e por que foi construído assim, no seu ritmo, **sem alterar código**.

`teach` apoia-se em `how.md` (funcionamento atual) e `why.md` (histórico e motivação). Primeiro oriente-se no código para entender o básico, depois execute `how.md` e `why.md` (em paralelo quando houver subagentes) e combine os resultados em uma única explicação clara. Preserve intactos os marcadores de confiança e `[Inferência]` vindos de `why.md` (lá, atenuações são achados reais, não estilo).

1. **Escolha o pouco que a pessoa deve levar:** baseie-se no motivo da pergunta (vai alterar, revisar, depurar ou é nova na área) e no que ela já demonstrou saber na conversa (pule o que ela claramente já domina; aprofunde onde está a pergunta).
2. **Deixe `how.md` e `why.md` trabalharem, sem refazer o trabalho deles:** ajuste a escala ao pedido (ambos para um subsistema; apenas um deles pode bastar para uma mudança pequena).
3. **Comece com uma definição simples:** nomeie a coisa e diga o que é em termos gerais, como um engenheiro sênior falaria em voz alta, e conecte imediatamente ao caso do projeto (*"em X, usamos isso para..."*). Construa a partir daí: como funciona, razões profundas e casos de borda. Percorra o que acontece quando alguém executa a ação (ex.: abre um chat longo, rola a tela) quando isso ajuda a entender — listar funções e constantes é referência, não ensino. Dê a menor resposta completa primeiro (1 ou 2 frases, nunca um muro de texto) e expanda conforme a pessoa pedir.
4. **Mantenha uma conversa, não uma palestra nem teatro pedagógico:** ofereça aprofundar ou avançar seguindo o ritmo do usuário. Sem quizzes, sem `"Pausa"`, sem pedir para repetir com as próprias palavras e sem rótulos artificiais (*"a grande sacada"*, *"TL;DR"*, *"aqui é a parte complicada"*, *"aqui fica interessante"*). Em execução de turno único sem humano ao vivo, entregue de forma limpa e coloque a oferta de aprofundamento no final.
5. **Mostre, não apenas conte — e construa diagramas peça por peça:** abra o diff, o código ou o debugger quando for o jeito mais rápido de explicar. Para fluxos com 3 ou mais partes móveis, **nunca** desenhe um diagrama único com tudo de uma vez (especialmente guardado para o fim — isso é referência, não ensino). Desenhe uma série curta em Mermaid onde cada diagrama redesenha o anterior adicionando **uma** peça nova: por exemplo, para `A → B → C`, primeiro desenhe `A → B`, depois redesenhe adicionando `C`, e depois redesenhe adicionando a seta de retorno. Um ponto simples e único não precisa de figura.

## Padrão de prosa e densidade

Escreva em linguagem clara seguindo `prose-cleanup.md`, como explicando a um colega em voz alta. Seja conciso sem ser seco: corte enchimento e mantenha o mecanismo concreto. Use este exemplo como densidade-alvo:

> *"A virtualização roda em duas partes, uma para renderizar e outra para carregar do disco. Quando um item sai além do buffer, tanto seu nó no DOM quanto seus dados em memória são removidos."*

- Prefira pontos a vírgulas encadeadas (no máximo 1 ou 2 vírgulas por frase; divida frases carregadas).
- Dê um único nome a cada conceito e mantenha-o.
- Evite frases-espelho (*"A sem B, ou B sem A"*) e fechos prontos (*"o resto decorre naturalmente"*, *"tudo se encaixa"*).
- **As palavras dos passos acima são instruções internas para você, nunca cabeçalhos para imprimir na resposta.** Não ecoe esta estrutura como títulos ou frases prontas.

**Resposta:** a explicação direta em si, nunca um relatório sobre o que você fez para prepará-la. Abra com o ponto principal, siga com o relato claro do que é, como funciona e por quê, e feche com os fios que valem explorar com `how.md` ou `why.md`.
