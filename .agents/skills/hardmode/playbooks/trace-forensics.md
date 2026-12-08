# Playbook: Trace Forensics

**Você é dono do diagnóstico a partir do artefato capturado.**

Diferente de `runtime-forensics.md` (que instrumenta um processo vivo), aqui a captura já existe. O artefato é um conjunto de dados fixo: leia e consulte-o, sem reexecutar a aplicação. Use ferramentas genéricas adequadas ao formato (parser de `.cpuprofile` / `.json.gz`, leitor de spindump, ferramenta de `.heapsnapshot`).

1. Identifique o formato e carregue com a ferramenta adequada. Processe artefatos grandes em subagente ou via script auxiliar (`../principles/guard-the-context-window.md`), mantendo apenas o resultado reduzido no fluxo principal.
2. Transforme o artefato bruto em um formato consultável antes de interpretar (ex.: despejar amostras, frames ou nós em SQLite ou tabela filtrável).
3. Afune até a causa: consulte os frames que concentram mais tempo e percorra a árvore de chamadas até o caminho quente; em vazamentos, siga a cadeia de retenção até a raiz de GC; em spindumps, localize a thread presa em CPU ou bloqueada e seu motivo de espera.
4. Atribua ao código-fonte: mapeie o frame quente para arquivo, símbolo e linha usando os símbolos do próprio artefato. Um frame sem mapeamento para código ainda não é diagnóstico — resolva os símbolos ou declare explicitamente que o artefato não os contém.
5. Se existir uma captura pareada (antes/depois), faça o diff entre os artefatos para confirmar. Caso contrário, marque o achado como a hipótese mais forte sustentada pelo artefato, não como causa confirmada.
6. Entregue um diagnóstico citado sem aplicar fix (salvo se pedido) e encaminhe para `bug-fix.md` ou `perf-issue.md`. Mantenha o checkpoint em uma linha: `throughput checkpoint: n/a, forensics somente leitura`.

**Resposta final:** artefato e formato, achado reduzido, localização no código, caminhos dos artefatos e se houve captura pareada confirmando o achado.
