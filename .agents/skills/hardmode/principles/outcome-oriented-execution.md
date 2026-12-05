# Execução Orientada ao Estado Final (`outcome-oriented-execution`)

**Quando aplicar:** Durante reescritas e migrações planejadas com fronteiras de fase explícitas.

Otimize para o estado final verificável, em vez de preservar estados intermediários suaves com código descartável de compatibilidade.

**Por quê:** Manter cada passo intermediário totalmente estável costuma gerar camadas temporárias que viram dívida permanente. Converja para a arquitetura alvo e prove corretude nas fronteiras explícitas de verificação.

**Regra central:**
- Priorize integridade do estado final sobre estabilidade transitória.
- Quebra intermediária é aceitável quando planejada, delimitada e reversível.

**Guardrails:**
- Use apenas em reescritas e migrações planejadas com fases explícitas.
- Declare antecipadamente onde quebras temporárias são aceitáveis.
- Mantenha checagens de alto sinal nas áreas tocadas durante a migração.
- Exija verificação estática e em tempo de execução completa ao concluir o plano.
