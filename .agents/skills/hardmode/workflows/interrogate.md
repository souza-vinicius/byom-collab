# Interrogate

**Quando aplicar:** Revisão adversarial de uma mudança, PR ou design para tentar quebrá-lo antes de entregar. **Apenas achados provados por execução sobrevivem.** Relate os achados; não aplique correções durante a interrogação.

## Fase A: Frame

- O escopo é o que o usuário nomear; caso contrário, é o diff da branch desde o merge-base com a branch principal até a árvore de trabalho atual.
- Reformule a intenção da mudança em 2–3 frases claras com base no pedido, commits e descrição do PR. Pergunte ao usuário apenas se a intenção for genuinamente ambígua.

## Fase B: Fan out adversarial

Siga a preparação isolada de `arena.md` (worktrees separados com eventuais mudanças não commitadas copiadas para cada um; `painel-diverso` se suportado).
- **Degradação graciosa (single-agent):** Assuma explicitamente o papel adversarial em uma passagem dedicada, sem defender o código escrito anteriormente.

Dê a cada adversário o escopo, a intenção e este brief exato:

> Tente quebrar esta mudança. Prove cada achado executando contra o código real: um teste falhando, um script de reprodução ou saída de comando que demonstre o comportamento incorreto. Para um design ou plano, rode um protótipo ou sonde a árvore atual. Mantenha os scripts de reprodução no seu próprio worktree. Relate cada achado com: título, comando exato, saída impressa e comportamento exigido pela intenção. Descarte qualquer coisa que você não executou — isso exclui opiniões de estilo, nomenclatura, estrutura ou riscos que dependeriam de mudanças futuras. "Nenhum achado" é um resultado válido.

## Fase C: Verify

Verifique pessoalmente cada achado reexecutando o comando informado (`../principles/prove-it-works.md`):
- Mantenha apenas achados cuja saída prova a falha **e** a falha viola a intenção.
- Descarte o restante e registre o motivo.
- Mescle achados que compartilham a mesma causa-raiz.

Diferente de `arena.md`, não há escolha de vencedor nem enxerto: adversários diferentes encontram falhas diferentes, então o veredito preserva **todos** os achados verificados.

## Saída

- **Intenção:** reformulação objetiva do que a mudança deve fazer.
- **Achados verificados:** para cada um, comando exato, saída observada, como viola a intenção e quais adversários o encontraram. Escreva `"nenhum achado verificado"` quando nenhum sobreviver.
- **Descartados:** por adversário, contagem de achados descartados e motivo.
