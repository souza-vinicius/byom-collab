# Catch-up da Sessão (`catch-up`)

**Quando aplicar:** Para atualizar o operador sobre tudo o que mudou nesta conversa desde a última mensagem que ele escreveu, em linguagem simples e pequenos visuais, listando cada decisão pendente com detalhes suficientes para ele decidir apenas a partir da resposta.

## Coleta (estritamente somente leitura)

- Mantenha este turno somente leitura. Gere visuais apenas com dados que você já tem: não altere código, não inicie apps ou jobs e não poste nada externamente.
- Considere como janela desde a última mensagem **que o usuário escreveu** (notificações de sistema e resultados de subagentes não são mensagens do usuário). Assuma que o usuário lembra da sua última mensagem e de nada depois dela.
- Reúna trabalho próprio, relatórios de subagentes e mensagens na conversa desde então. Confira o estado atual de cada PR, execução de CI ou agente tocado. Valide cada número contra os fatos de origem e avise explicitamente se corrigir algum número anterior.
- **Item de ação:** uma decisão ou passo que **apenas o usuário** pode tomar (escolha de produto, aprovação, ação irreversível ou acesso que você não tem).
  - Inclua qualquer item ainda aguardando o usuário, **mesmo que tenha sido levantado antes da última mensagem dele**.
  - Trabalho que você mesmo pode executar não é item de ação. Nunca invente decisões para preencher a resposta.
  - Se algo que o usuário não pediu e o trabalho não precisa for irreversível e estiver esperando por ele, dê 1 linha e nenhum visual.
- Para cada item (ou grupo compartilhando a mesma decisão), colete: link, o que muda para os usuários, evidência da sua recomendação, risco e sua escolha recomendada. Escreva `"desconhecido"` para qualquer fato necessário que você não saiba, e omita links que não tiver.

## Redação e orçamento de palavras

Use a voz de `plain-language.md` (frases curtas, palavras comuns, sem jargão; diga *"os testes passaram"* em vez de *"CI verde"*; omita hashes, caminhos de arquivo, números de build e contagens de teste salvo se o usuário precisar deles para agir; chame PRs, branches e agentes por nomes que o usuário reconheça).

- **Gaste palavras nas decisões, não na história:** mantenha "o que aconteceu" curto (abaixo de ~100 palavras sem contar visuais, e menor se pouco aconteceu). Dedique ~30 palavras por item de ação. Nunca corte itens nem resuma a ponto de substituir a lista por contagem ou link: a resposta sozinha deve bastar para decidir.
- **Abertura (1 frase curta):** nomeie o que espera pelo usuário, ou diga que nada espera. Se nada aconteceu e nada espera, diga isso e pare.
- **O que aconteceu (imagens primeiro):** incorpore screenshots/vídeos produzidos inline, depois diagramas úteis. Em seguida, 1 bullet curto por pedido do usuário dizendo o que resultou dele e se está `concluído`, `em execução`, `falhou` ou `não verificado`. Escreva como falaria em voz alta (*"A busca ficou lenta por falta de índice"*, não *"Revisão busca: feito"*). Mencione bugs encontrados e corrigidos no caminho. Cada linha deve fazer sentido isolada. Nunca marque como concluído algo que ainda espera pelo usuário. Abaixo do resumo, no máximo 3 linhas curtas que mudam o que o usuário sabe ou precisa fazer, e 1 linha nomeando trabalho restante que você mesmo fará.
- **Itens aguardando decisão:**
  - *Item único:* 1 bullet com a decisão, sua recomendação (passos pré-requisito e ações irreversíveis vêm primeiro), o que muda para os usuários, evidência e risco — nomeando o item uma única vez.
  - *Vários itens compartilhando uma decisão:* escreva a decisão e a recomendação uma vez, depois 1 bullet por item **do mais arriscado primeiro**: link/nome, o que muda para os usuários, evidência e risco (mesmo quando baixo, ex.: *"Risco baixo: só mudam as cores."*). Só nomeie recomendação individual se divergir da do grupo. Cite o custo de esperar apenas quando for além de mero atraso (ex.: prazo ou perda de dados).
  - *Escolha entre opções:* liste cada opção considerada com o que ela entrega ao usuário, o que custa e seu estado atual. Esses custos já são o risco (sem linha separada de risco).

## Visuais

- Um visual é uma imagem (screenshot, vídeo, diagrama Mermaid ou gráfico gerado). **Uma tabela Markdown não é visual**, mesmo com colunas de antes e depois.
- Desenhe apenas quando for mais fácil captar em imagem do que em frases (como um sistema funciona, pilha de PRs/dependências com estado, antes/depois de fix, opções lado a lado). Nunca desenhe lista de status, lista de itens de ação nem caixas soltas sem conexão. Nunca dê o mesmo fato duas vezes no texto e no visual.
- Mantenha cada diagrama legível num relance: no máximo **6 caixas**, com no máximo **8 palavras** por caixa, usando rótulos em linguagem comum (nunca tags como `"Tests: pass"`).
- Incorpore screenshots/vídeos inline para mudanças visuais; se uma mudança visível não tiver screenshot, marque sua linha de resumo com `"Sem screenshot ainda"` e descreva ali o que mudou na tela. Nunca invente números, telas não capturadas nem links inexistentes.
