# How (Explicação Arquitetural)

**Quando aplicar:** Para perguntas *"como X funciona?"*, walkthroughs de subsistema antes de alterar código, e dúvidas de posicionamento/camadas (*"onde isso deve viver?"*, *"qual módulo é dono disso?"*). Para motivação histórica, use `why.md`.

Se o escopo estiver ambíguo, declare sua interpretação e explore diretamente (o usuário pode redirecionar depois).

## 1. Explorar e explicar (somente leitura)

- **Com subagentes:** Delegue para um subagente somente leitura (sem edição de arquivos) com a pergunta do usuário e este brief:
  > Escreva uma explicação arquitetural para um engenheiro sênior que ainda não conhece esta área. Explore a base de código em modo somente leitura e entregue um modelo mental sólido — pontos de entrada, fluxo de dados/controle, donos de estado, fronteiras e invariantes — com citações reais de `arquivo:linha`, claro o bastante para a pessoa começar a trabalhar ali com confiança.
- **Degradação graciosa (single-agent):** Execute a mesma exploração somente leitura diretamente, filtrando leituras para não poluir o contexto (`../principles/guard-the-context-window.md`).

## 2. Apresentar

Apresente a explicação consolidada com pequenos ajustes de clareza ou contexto da conversa, sem reescrevê-la em prosa genérica (`prose-cleanup.md`).
