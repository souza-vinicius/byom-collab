# Technical Writing (Padrão de Escrita Técnica em Camadas)

**Quando aplicar:** Ao escrever ou revisar documentação, RFCs, READMEs, guias, descrições de PR ou mensagens de commit.

Escreva para que um engenheiro cansado entenda na primeira leitura.

- Corte toda palavra que não faz trabalho real.
- Use a palavra curta do dia a dia (*"usar"*, não *"utilizar"*).
- Quando uma regra piorar a frase, reescreva de outro modo ou ignore a regra naquela frase.
- Escreva o símbolo, arquivo, flag ou comando real — nunca um sinônimo vago.
- Não invente jargão. Explique qualquer padrão nomeado na primeira menção.
- Seja específico: não escreva *"mudanças de schema podem causar problemas"*, escreva *"renomear uma coluna quebra o build"*.

## 1. Escolha o modo primeiro (Diátaxis)

Um documento, um modo. Não misture modos no mesmo texto — divida e crie links.

- **Tutorial (aprender fazendo):** diga o que o leitor vai construir; cada passo gera um resultado visível que você descreve; explicações ficam em uma cláusula curta com link.
- **How-to (passos para um objetivo):** resolve um problema prático assumindo competência; foco em ação direta; nomeie o guia pela tarefa.
- **Referência (consulta de fatos):** apenas descreva, de forma seca, completa e precisa, espelhando a estrutura do artefato descrito.
- **Explicação (entendimento e porquês):** um tópico delimitado com contexto, decisões de design, histórico, restrições e alternativas. Opinião técnica fundamentada só cabe aqui.

## 2. Frases diretas para o leitor

- Fale diretamente com o leitor (*"você"*), no tempo presente.
- Diga quem faz o quê (voz ativa).
- Escreva instruções como comandos diretos; coloque a condição ou o aviso **antes** da ação que ele protege e o caso mais comum primeiro.
- Sem jargões de marketing, sem *"por favor"* e nunca *"simplesmente"*, *"facilmente"* ou *"rapidamente"* em procedimentos.
- Não pré-anuncie o que vai dizer no parágrafo seguinte e não comece frases consecutivas com a mesma expressão.
- Links devem dizer claramente para onde apontam.
- Títulos carregam o ponto principal, em *sentence case*, com um único `h1` por página e sem pular níveis.
- Listas numeradas para sequências; marcadores para todo o resto; itens com estrutura paralela.
- Código em fonte monoespaçada; elementos de interface em **negrito**; evite *"etc."*.

## 3. Uma carga por vez (Clareza e baixa ambiguidade)

- Uma instrução por frase; uma ideia principal por frase no restante do texto.
- Quebre instruções acima de ~20 palavras e frases descritivas acima de ~25 palavras.
- Dê um único significado a cada termo e use o mesmo verbo para a mesma ação em todo o documento.
- Mantenha palavras restritivas (*"apenas"*, *"não"*) coladas ao termo que modificam.
- Garanta que todo pronome (*"isso"*, *"ele"*, *"qual"*) aponte para um único referente óbvio — nunca use *"isso"* para apontar para uma oração inteira.
- Evite barras (`a/b`), `"(s)"`, expressões idiomáticas e abreviações latinas obscuras.

## 4. Regras de PR, Commit e Repositório

- Aplique `prose-cleanup.md` a todo documento tocado por este workflow.
- Descrições de PR e mensagens de commit seguem todas as camadas acima (exceto Diátaxis). O corpo do PR é um briefing legível em menos de 1 minuto — nunca cole logs brutos, listas de SHAs ou tabelas gigantes; coloque-os em arquivo ou comentário e linke.
- Textos de interface de produto (UX copy) seguem o guia de copy do produto, não esta spec.
- Use caminhos reais de arquivo. Toda contagem ou afirmação sobre árvore de arquivos precisa ser verdadeira no commit que a entrega, incluindo o comando que a regenera quando aplicável.
