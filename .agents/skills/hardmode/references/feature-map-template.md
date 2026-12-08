# Template de Mapa de Funcionalidades (`feature-map-template`)

Use este modelo ao criar o diretório `features/` dentro de uma skill local de verificação gerada por `../workflows/create-verification-skill.md`.

## Estrutura de `features/README.md`

```markdown
# Mapa de verificação: <Nome do App>

Este diretório é a fonte mantida para provar o comportamento observável do ponto de vista do usuário. Leia este índice antes de acionar a aplicação e siga o arquivo da funcionalidade correspondente.

## Precondições baseline

- Suba a aplicação localmente com diretório de dados descartável (ex.: `/tmp/<app>-verify-$RUN_ID`) para permitir execuções concorrentes isoladas.
- Execute o comando de health-check (`doctor`) confirmando URL, revisão do build, diretório de dados e autenticação válida.
- Nunca dirija uma instância que não foi iniciada pela execução atual de verificação.

## Convenções de execução

- Comece cada receita a partir do estado baseline salvo indicação explícita em contrário.
- Prefira identificadores estáveis (roles ARIA, nomes acessíveis, `data-testid`, comandos literais) em vez de coordenadas ou seletores CSS frágeis.
- Restaure dados semeados após mutações; nunca apague artefatos de prova durante a limpeza.

## Padrão de prova e reporte de pulos

- Capture a ação do usuário e o estado resultante, não apenas a tela final.
- Prova de UI: snapshot acessível ou árvore de elementos + screenshot com a identidade da aplicação visível.
- Prova de CLI: comando exato, stdout, stderr e exit code.
- Prova de mutação: segunda leitura independente (somente leitura) confirmando o valor persistido.
- Se um caminho for inalcançável, reporte o comando tentado e a precondição faltante; nunca reporte caminho pulado como verificado por outra rota.

## Funcionalidades mapeadas

- [Funcionalidade A](./funcionalidade-a.md): resumo curto do que cobre.
```

## Contrato de cada arquivo `features/<funcionalidade>.md`

Cada arquivo começa com um título H1 e um parágrafo descrevendo o comportamento visível para o usuário, seguido de **exatamente quatro seções H2 nesta ordem** (sem detalhes internos de implementação):

1. `## Sub-features`: IDs curtos com uma linha descrevendo cada comportamento.
2. `## Como chegar (visão do usuário)`: todos os pontos de entrada reais (menu, URL, atalho, comando CLI).
3. `## Executando com <harness>`: começa com `Precondições:` e lista passos pareando ação do usuário + comando exato + resultado observável esperado.
4. `## Armadilhas (Gotchas)`: pré-condições de dados, delays, falhas silenciosas ou restrições que invalidam uma verificação.
