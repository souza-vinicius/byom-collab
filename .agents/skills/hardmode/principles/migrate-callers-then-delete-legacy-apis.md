# Migrar Chamadores e Deletar API Legada (`migrate-callers-then-delete-legacy-apis`)

**Quando aplicar:** Ao introduzir uma nova API interna enquanto ainda existem chamadores da antiga.

Migre todos os chamadores e delete a API legada na mesma onda, em vez de manter camadas de compatibilidade.

- Atualize os testes para validar o novo contrato e remova testes que protegiam apenas detalhes da implementação antiga.

**Quando se aplica:**
- Nenhum usuário externo depende de retrocompatibilidade.
- O projeto comporta mudanças coordenadas que quebram a API interna.
- A nova API faz parte de uma iniciativa de simplificação ou refatoração.
