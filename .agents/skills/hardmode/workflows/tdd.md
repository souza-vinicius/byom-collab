# TDD (Bug Fix Orientado a Teste de Regressão)

**Quando aplicar:** Apenas quando o usuário pedir TDD/teste falhando/teste de regressão explicitamente, **ou** quando o bug tiver um alvo de teste local barato e óbvio. Pule quando o caminho de teste for caro, pouco claro ou depender de infraestrutura pesada de integração.

O objetivo é tornar o comportamento quebrado executável antes de alterar o código de produção: um teste de regressão focado que **falha antes do fix** e **passa depois**.

Não force um teste quando for impraticável (harness amplo demais, mocks frágeis, infraestrutura E2E lenta, estado exclusivo de produção ou churn grande de fixtures). Nesses casos, use a verificação executável mais próxima (script de reprodução, comando CLI, automação de browser, snapshot ou asserção de log).

## Fluxo

1. **Entenda o bug:** identifique comportamento esperado, comportamento atual, caminho afetado e a menor reprodução observável.
2. **Escolha a checagem mais estreita:** prefira o teste unitário, de componente ou de integração já existente naquele caminho. Não crie um framework de testes do zero só para cumprir ritual.
3. **Escreva o teste falhando primeiro:** adicione o menor teste focado que captura o bug. Codifique o comportamento esperado, não a implementação interna (`../principles/test-behavior-not-implementation.md`).
4. **Execute o teste antes do fix:** confirme que falha pelo **motivo exato do bug**. Se passar ou falhar por outra razão, corrija o teste/reprodução antes de tocar na produção.
5. **Corrija o bug:** aplique a menor mudança em produção que satisfaz o comportamento esperado preservando os contratos vizinhos.
6. **Reexecute o teste de regressão:** confirme que agora passa.

## Guardrails

- Prefira **nenhum teste novo** a um teste ruim (que só testa mocks, trava detalhes internos, depende de timing/estado global ou será apagado logo após o fix).
- Nunca altere testes apenas para bater com uma implementação errada.
- Nunca enfraqueça asserções existentes salvo quando o comportamento esperado realmente mudou.
- Mantenha o teste focado no bug, sem churn de fixtures não relacionadas.
- Se o bug for intermitente (*flaky*), torne o teste determinístico sempre que possível e documente o sinal travado.

## Evidência na resposta

Reporte evidência executada, não apenas o veredito:
- Nome do teste/checagem falhando antes do fix e a falha produzida.
- Execução passando após o fix e validações vizinhas rodadas.
- Se não foi possível demonstrar falha prévia, explique por quê e nomeie a checagem de regressão usada no lugar.
