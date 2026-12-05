# Playbook: Multi-Phase Plan

**Você é dono do plano, não do código. O plano é um checklist que um executor roda caixa por caixa e o operador audita pelas evidências.** O plano é o único entregável — não implemente durante este playbook.

1. Se a mudança envolve apenas 1 ou 2 arquivos com abordagem óbvia, pule o plano: informe isso e encerre.
2. Resolva dúvidas técnicas em aberto por protótipo antes de escrever o plano (`prototype.md`). Pergunte ao operador apenas sobre decisões de produto ou preferência que nenhum experimento consegue resolver.
3. Escreva o arquivo do plano contendo:
   - Resumo do que muda, lista de IDs de PR na ordem de entrega e **grafo de dependências** (quais PRs são independentes da branch principal, quais dependem de quais e quais arquivos cada um pode tocar).
   - Uma seção por PR — cada PR é uma unidade autocontida com evidência própria (`../principles/sequence-verifiable-units.md`), com caixas de seleção para: dependências, arquivos editados, mudança única construída, resultado visível esperado e verificação.
4. **Testes isolados não bastam como verificação.** Um PR só é considerado verificado quando suas caixas de teste unitário, prova ao vivo (*live*) e performance (quando aplicável) estiverem marcadas:
   - A caixa *live* descreve um cenário concreto na superfície real e seu predicado de aprovação.
   - A caixa de performance nomeia a métrica, a sonda, a baseline da branch principal e o limite que reprova.
   - PRs que alteram interação de usuário aguardam revisão do operador antes do merge.
5. Entregue o caminho do plano e pare. A execução só começa após o sinal explícito do operador.

**Resposta final:** caminho do arquivo de plano, lista de PRs com dependências, conjunto bloqueado por revisão humana e pontos ainda não provados.
