# Ablação de contexto: o que o texto realmente compra

O objetivo não é "medir qualidade do agente". É decidir, com evidência, se um conjunto de docs paga o que custa em janela. A unidade de decisão é o conjunto, não a frase.

## Desenho

- **A:** todos os docs atuais.
- **B:** docs podados, só domínio e armadilhas.
- **C:** raiz mínima, sem docs de apoio.

O código, os testes e as dependências são idênticos. A única diferença é o texto sob teste. Se o código muda entre condições, a ablação mede outra coisa.

Use 3 réplicas frescas por condição. "Fresca" significa snapshot novo, sem cache de conversa, sem `.git`, sem branch, sem SHA. O `context_ablation.py` já copia sem `.git`, remove docs fora da condição e sanitiza SHA/refs nos docs.

## Tarefas

Escolha 1 ou 2 tarefas reais e representativas:

- uma que exija ler contrato, tipo ou schema;
- uma que exija seguir uma armadilha de domínio;
- uma que tenha check automatizado barato (teste, lint, typecheck, script de política).

Evite tarefa trivial que passa em qualquer condição e tarefa tão aberta que o juiz vira opinião. Congele o enunciado, o estado inicial e o critério de aceitação antes de rodar.

## Regra de poda, antes de rodar

Escreva no config e no relatório:

```text
Manter A se mediana(A) >= mediana(B) + 2.0; caso contrário, apagar A e ficar com B.
```

O 2,0 é a menor diferença que você aceita pagar em contexto. Se a métrica é binária (passa/falha), use taxa de sucesso e uma diferença que faça sentido, por exemplo 1 de 3 réplicas. Não mude a regra depois de ver o placar. Se mudar, registre e rode de novo; não maquie o resultado.

C é controle. Se C empata ou ganha de B, os docs podados não compraram nada. Se B ganha de A, o conjunto completo está pagando para atrapalhar.

## Comando de avaliação

O comando é do repositório, não da skill. Exemplos:

```bash
python -m pytest -q
pnpm test && pnpm lint && pnpm typecheck
python scripts/policy_check.py
```

O script captura stdout/stderr, exit code e duração. Se o comando imprime `SCORE=<número>`, o regex do config extrai o score; sem isso, usa exit code (1.0 para sucesso, 0.0 para falha). Score de exit code é grosseiro: prefira um teste que conte casos ou um relatório com score.

## Juiz cego

O juiz precisa ser de outra família de modelos, não o modelo que escreveu os docs e não o mesmo que gerou a mudança. Ele vê:

- `judge-bundle/candidate-XX/` com stdout, stderr, run.json neutral e artefatos;
- a rubrica de 0 a 10;
- nenhum rótulo A/B/C, nenhum caminho de snapshot, nenhum `judge-mapping.json`.

Rubrica mínima:

- 0-2: não resolve; quebra contrato ou teste.
- 3-5: resolve parcialmente; falta borda ou evidência.
- 6-8: resolve; checks passam; desvios pequenos.
- 9-10: resolve com generalização e evidência clara.

O juiz devolve `[{candidate, score, rationale, evidence}]`. O mapa de condições fica fora do bundle. Se o juiz viu o mapa, o julgamento não vale.

## Auditoria de transcrição

Para cada réplica, registre:

- arquivos abertos pelo agente (tool calls de leitura, `cat`, editor);
- arquivos que estavam no contexto e nunca foram abertos;
- comandos rodados;
- tempo e tokens estimados.

Doc que nenhuma réplica abriu é candidato a peso morto, link quebrado ou documentação que o agente não sabe que existe. Antes de apagar, verifique se o roteador aponta para ele. Se não aponta, o problema é o roteador.

## Análise

- Use mediana, não média, com n=3.
- Reporte as três réplicas, não só a mediana.
- Compare A vs B pela regra pré-registrada; C é controle.
- Separe checks automatizados de score do juiz. Um juiz feliz com teste vermelho não é aprovação.
- Se A e B empatam nos checks e o juiz dá 2 pontos a A, a decisão é da regra, não do desejo.

## Confundidores

- **Tarefa fácil demais:** todas as condições passam; não há sinal.
- **Tarefa dependente de código:** docs não fazem diferença; escolha outra.
- **Docs diferentes em conteúdo e formato:** o juiz pode reagir ao formato. Padronize títulos e tamanho quando possível.
- **Não determinismo:** temperatura, cache, rede. Fixe seed quando existir; rode 3 réplicas.
- **Vazamento de rótulo:** nome de snapshot, path no stdout, `run.json` com condição. O bundle neutral resolve; confira.
- **Juiz da mesma família:** compartilha viés com o modelo que gerou o texto.
- **Regra movida:** mudou depois do placar; o resultado não é pré-registrado.
- **Docs não removidos:** README, `docs/index.md` ou `.cursor` que ficaram em todas as condições. Confira o `manifest.json`.

## Entregáveis

- `manifest.json`: o que ficou e o que saiu por snapshot, bytes e tokens.
- `results.json`: scores, medianas, decisão.
- `judge-bundle/` e `judge-mapping.json`.
- `audit-report.md` com o antes/depois.
- Checks novos commitados antes da poda.

Se o conjunto perdedor não for apagado, a ablação foi teatro. A regra de poda existe para ser obedecida.
