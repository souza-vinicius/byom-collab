# Proteger a Janela de Contexto (`guard-the-context-window`)

**Quando aplicar:** Quando o contexto estiver enchendo com saídas extensas, arquivos longos, leituras repetidas ou planejamento amplo.

**Por quê:** Estouro de contexto degrada a qualidade do raciocínio, introduz perdas por compactação e trava o progresso.

**Padrão:**
- Delegue trabalho volumoso (varreduras, leitura de logs longos, exploração ampla) para subagentes quando o ambiente suportar; mantenha apenas sínteses objetivas no fluxo principal, nunca payloads brutos.
- Em ambientes *single-agent*, filtre saídas antes de ler (`head`, `rg`, recortes de linhas) e divida o trabalho em fases pequenas com escopo limitado por etapa.
- Dimensione fases e limite arquivos por rodada levando em conta o custo de contexto das ferramentas.
