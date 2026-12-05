# Playbook: Eval (Avaliação Cega de Skills e Prompts)

**Você é dono do desenho experimental. Planeje, faça cegamento (*blinding*), execute e sintetize.** Escale o desenho ao impacto da mudança: pule evals completas em correções mecânicas e use apenas os controles capazes de alterar a decisão de merge.

## Regras inegociáveis de cegamento

- Nunca use as palavras `eval`, `test`, `judge`, `experiment`, `rubric`, `score`, `compare`, `benchmark`, `candidate` ou `arena` em qualquer diretório, arquivo ou prompt visível ao candidato.
- O prompt do candidato deve parecer um pedido orgânico de usuário: declare o objetivo, nunca o metaprocesso.
- Sem pistas indutoras (*chain-eliciting cues*): não peça ao candidato que liste quais skills, princípios ou arquivos aplicou; avalie adesão pela forma real do código e dos artefatos, nunca por autorrelato.
- Higienize nomes de diretórios e slugs (use nomes naturais de projeto).
- Nunca informe ao candidato que existem outros candidatos.
- O juiz sabe que está julgando, mas vê apenas rótulos neutros — nunca nomes de modelos.
- Ao comparar duas variantes em pares, troque a ordem A/B em duas passadas (inversões de vencedor contam como empate) para cancelar viés de posição, e verifique se o vencedor não ganhou apenas por ser mais prolixo (*verbosity bias*).

## Passos

1. **Enquadre e pré-registre:** congele variantes, tarefas, checagens determinísticas, regra de exclusão e limiar de promoção antes de rodar. Pareie a variante contra um braço de controle sem modificação nas mesmas células `(tarefa, modelo)`. Inclua tarefa de controle negativo quando a mudança puder disparar em excesso. Em edições compostas, faça ablação para não carregar cláusulas mortas. Defina checagens determinísticas primeiro; escreva rubrica de 3–6 critérios apenas para dimensões subjetivas, mantendo ambas ocultas dos candidatos.
2. **Prepare ambientes higienizados:** diretório isolado por candidato com a variante instalada e apenas o contexto que uma tarefa real teria.
3. **Escreva prompts orgânicos:** faça um piloto na baseline antes de escalar para descartar efeitos de teto ou piso.
4. **Execute N candidatos em paralelo** seguindo a Fase B de `../workflows/arena.md` (em diretórios isolados). Rode `k >= 2` tentativas independentes por célula quando a variância estocástica puder inverter o veredito (reporte dispersão ou `pass^k`, marcando diferenças dentro do ruído como inconclusivas).
5. **Avalie deterministicamente primeiro; depois rode um juiz cego** (de outro modelo/fornecedor quando suportado, conforme Fase C de `../workflows/arena.md`; pule o juiz se checagens determinísticas já decidirem).
6. **Verifique adesão e ausência de contaminação pelos registros reais da execução**, nunca por autorrelato: confirme que o tratamento leu a variante e o controle nunca acessou variantes irmãs, histórico git ou outras execuções. Se houver desistências ou não adesão, reporte os totais *intention-to-treat* antes de qualquer recorte *per-protocol*.
7. **Leia todas as saídas pessoalmente** de ponta a ponta e compare com o veredito do juiz. Divergência indica viés ou rubrica ambígua. Quando a saída for prosa ou julgamento humano, inclua pares cegos baseline-vs-variante para o operador avaliar diretamente.

**Resposta final:** variante testada, checagens e rubrica, notas por candidato, veredito do juiz (se rodado), pares cegos, síntese e recomendação clara (`promover`, `enxugar` ou `rejeitar`).
