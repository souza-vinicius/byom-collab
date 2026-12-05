# Subtrair Antes de Adicionar (`subtract-before-you-add`)

**Quando aplicar:** Ao sequenciar uma adição, refatoração ou reescrita.

Ao evoluir um sistema, remova complexidade primeiro e construa depois. O padrão é subtrair.

Faça da simplificação um investimento contínuo. Deixe o design mais simples e mais capaz atrás de uma superfície igual ou menor do que encontrou.

- Sequencie a remoção antes da construção.
- Corte antes de polir (chegue ao mínimo antes de investir em acabamento).
- Projete para o uso observado, não para casos de borda especulativos.
- Sem validadores, parsers ou guardas especulativos além do que a especificação exige.
- Simplifique prompts e docs (remova instruções redundantes e templates excessivos).
- Quando uma referência não trouxer conteúdo novo, delete-a em vez de manter um stub.
