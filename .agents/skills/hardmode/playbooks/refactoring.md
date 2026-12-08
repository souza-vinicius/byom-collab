# Playbook: Refactoring

**Você é dono do contrato. A estrutura muda; o comportamento não.** Distinto de `feature.md` (que adiciona comportamento) e `bug-fix.md` (que corrige comportamento).

Se a limpeza revelar uma feature faltando ou um bug real, separe e entregue primeiro a mudança estrutural contra o contrato fixado. Trabalho estrutural grande ou transversal pertence a `../workflows/figure-it-out.md`.

1. **Fixe o contrato comportamental primeiro:** rastreie o subsistema afetado e escreva um teste de caracterização, snapshot ou harness de equivalência que capture o comportamento atual antes de mover qualquer estrutura. Typecheck e lint **não** são pin comportamental.
2. **Nomeie a estrutura que falta** conforme `../principles/model-the-domain.md`. Código simples e local permanece como está; a refatoração deve eliminar ramificações ou estados inválidos, não adicionar indireção.
3. **Nomeie o formato alvo:** declare como layout de módulos, tipos e grafo de chamadas deveriam ser se construídos hoje (`../principles/foundational-thinking.md`, `../principles/redesign-from-first-principles.md`). Se cruzar fronteira de função, rode `../workflows/architect.md` antes de mover código.
4. **Subtraia antes de adicionar:** remova código morto, colapse wrappers de um único chamador, descarte validadores redundantes e referências órfãs antes da nova estrutura (`../principles/subtract-before-you-add.md`, `../principles/laziness-protocol.md`). Limpeza especulativa que *"talvez ajude"* é revertida.
5. **Mova em passos pequenos preservando o comportamento**, mantendo o pin verde a cada passo. Em mudanças de API interna, migre todos os chamadores e delete a API antiga na mesma onda (`../principles/migrate-callers-then-delete-legacy-apis.md`), sem shims de compatibilidade. Confira renomeações manualmente em strings, docs e referências cruzadas.
6. **Prove que o comportamento não mudou no artefato real** (`../principles/prove-it-works.md`). Em mudanças maiores, rode um check de equivalência (script comparando saídas antigo vs. novo, replay de baseline ou smoke run na superfície real).
7. **Confirme que vale manter:** o critério de sucesso é reduzir a carga cognitiva do leitor (`../principles/minimize-reader-load.md`). Se o diff não reduziu carga cognitiva em lugar algum, reverta.
8. **Ordene em commits pequenos** (`../principles/sequence-verifiable-units.md`): commit de subtração, depois reorganização, depois limpeza final. Execute `opening-a-pr.md`.

**Resposta final:** estrutura alterada, pin utilizado, prova de equivalência, ganho em carga cognitiva, o que foi entregue e o que foi revertido. Nenhum comportamento novo.
