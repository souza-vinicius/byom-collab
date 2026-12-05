# Sequenciar em Unidades Verificáveis (`sequence-verifiable-units`)

**Quando aplicar:** Em trabalho multi-etapas (varreduras, migrações, séries de edições similares) e ao empilhar commits e PRs.

Organize o trabalho em unidades pequenas que terminem em um estado verificável, e não avance até a unidade atual estar verde.

- Em uma varredura, migração ou série de edições parecidas, cada unidade é um ciclo fechado: estado conhecido e bom → uma mudança → rodar a checagem → avançar. Rode a checagem por unidade mesmo quando uma ferramenta automática faz as edições.
- Entregue na ordem que prova o trabalho para o revisor: o teste falhando primeiro, depois o fix; a subtração antes do redesenho; a baseline antes da otimização. Cada commit deve se sustentar sozinho.
