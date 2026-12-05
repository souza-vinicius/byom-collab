# Architect

**Quando aplicar:** Antes de escrever código que cruza fronteiras de funções ou módulos, ou em trabalho não trivial onde pular direto para a implementação travaria o design no formato errado.

1. Rastreie cada sistema e arquivo que a mudança toca antes de editar código.
2. Esboce **duas arquiteturas diferentes** (tipos, assinaturas, estruturas de dados e fronteiras de módulo).
3. Escolha a opção em que:
   - cada pedaço de estado tem um único dono;
   - cada tarefa tem uma única forma clara de ser feita;
   - os chamadores precisam saber o mínimo possível.
4. Se workarounds começarem a se repetir, pare e redesenhe (`../principles/redesign-from-first-principles.md`) em vez de remendar.
5. Para um design grande, de alto risco ou contestado, execute `arena.md` em vez de esboçar sozinho.
