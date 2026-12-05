# Pensamento Fundacional (`foundational-thinking`)

**Quando aplicar:** Antes de escrever lógica — ao escolher tipos e estruturas de dados centrais, ordenar trabalho de infraestrutura vs. feature e identificar o que atores concorrentes compartilham.

Acerte o formato dos dados antes de escrever lógica, para que o código a jusante se torne óbvio.

- Defina os tipos centrais cedo, rastreie todos os padrões de acesso e escolha estruturas que correspondam aos caminhos dominantes. Elimine duplicação na estrutura, não em cada linha.
- Antes de compartilhar estado entre atores, pergunte o que acontece se outro ator modificá-lo concorrentemente. Se a resposta não for "nada", isole.
- Construa a base primeiro. Tudo o que ajuda todas as fases seguintes (CI, testes, tipos compartilhados) vem primeiro, depois de remover código morto. Mantenha commits pequenos e de propósito único.
