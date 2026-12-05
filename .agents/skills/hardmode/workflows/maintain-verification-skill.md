# Manter Skill Local de Verificação (`maintain-verification-skill`)

**Quando aplicar:** Periodicamente ou após mudanças relevantes na aplicação para manter uma skill `verify-*` e seu mapa `features/` fiéis ao comportamento real do app (`create-verification-skill.md`). A unidade de rigor é a funcionalidade (cobrir cada arquivo do mapa no código e ao vivo), sem burocracia frase por frase.

## Resultados possíveis (declare exatamente um)

- **`clean`:** todas as funcionalidades tiveram cobertura de código e execução ao vivo; nada a entregar (sem branch nem PR).
- **`changed`:** um único PR entrega correções comprovadas de documentação, harness ou mapa.
- **`blocked`:** a cobertura não pôde terminar ou uma correção provada não pôde ser entregue com segurança (diga exatamente o quê bloqueou).

## Escopo de edição

Edite **apenas** o diretório da skill de verificação (`SKILL.md`, `features/` e scripts de harness próprios). Nunca edite código do produto durante esta varredura: se o comportamento real divergiu do mapa, ou é drift de documentação (corrija o mapa) ou regressão do produto (reporte, nunca mascare no mapa).

## Passos

0. **Localize o alvo:** encontre a skill local de verificação do projeto (`verify-*/` com seções Launch/Drive e mapa `features/`). Vários candidatos → pergunte qual; nenhum → pare e aponte para `create-verification-skill.md` em vez de inventar um alvo.
1. **Higiene do índice:** leia `features/README.md` e compare com os arquivos irmãos, corrigindo entradas ausentes, extras, duplicadas ou mortas (manualmente, sem gerar inventário artificial).
2. **Onda de leitura de código:**
   - *Com subagentes:* lance um leitor somente leitura em paralelo por arquivo de funcionalidade para explicar como ela funciona hoje no código, apontar provável drift com citações e devolver uma receita concisa de verificação ao vivo (filhos nunca dirigem o app nem editam arquivos).
   - *Degradação graciosa (single-agent):* execute essa mesma auditoria somente leitura sequencialmente por arquivo.
3. **Reconcilie:** garanta um resumo por arquivo, funda receitas sobrepostas no menor número prático de estados do app, confira pontualmente os drifts citados (sem re-provar afirmações limpas) e varra alterações recentes buscando superfícies novas ausentes do mapa (exija caminho concreto no código antes de declarar ausente).
4. **Passagem ao vivo obrigatória (mesmo se o código parecer limpo):** o coordenador executa cada funcionalidade pelo menos uma vez seguindo o modelo de `Launch` da skill (instância longa sequencial para servidores/UIs, ou sessão isolada nova por execução para CLIs curtas — quem decide é o `Launch` da skill alvo) mantendo três invariantes o tempo todo:
   1. Nunca dirija uma instância sem health-check desde algo inesperado: rode `Doctor` antes da primeira execução, em cada sessão nova quando sessões forem a unidade, e após qualquer execução falha; onde `Doctor` não enxergar a falha (ex.: UI travada em processo saudável), reinicie para estado conhecido ou relance em vez de torcer para funcionar.
   2. As evidências já capturadas sobrevivem a toda limpeza, conferidas no disco em seu caminho nomeado (não presumidas).
   3. Nada que uma execução iniciou sobrevive à utilidade dessa execução — resíduos de iterações falhas são limpos mesmo com sessão travada ou encerrada (em instância compartilhada, limpe o resíduo, nunca a instância).
   Se uma falha de `Doctor` vier de drift da própria skill, corrija sob o escopo de edição e tente mais uma vez — **reiniciando apenas o que a correção invalidou, nada além** — antes de chamar a passada de `blocked`. Uma funcionalidade inalcançável recebe `verified-unreachable` apenas com o pré-requisito concreto (auth, permissão, OS, estado externo) e a rota tentada; se o mapa omitia esse pré-requisito, isso é drift. Qualquer correção de harness da triagem deve ser **re-executada ao vivo** antes de ir para entrega, e o teardown final ocorre após a última execução (incluindo essas re-provas).
5. **Triagem:** descrição errada ou ausente do ponto de vista do usuário → drift de doc (corrija); comportamento que funciona mas o harness não consegue acionar → lacuna de harness (corrija seguindo a mesma regra de helpers da geração: scripts executáveis + invocação documentada no corpo da skill); comportamento quebrado no app → lacuna do produto (registre para o usuário fora deste PR).
6. **Entregue ou encerre:** para `changed`, abra 1 PR com as correções provadas após reler todo arquivo alterado; para `clean` ou `blocked`, não abra PR e reporte o resultado e a cobertura honestamente (mantenha notas curtas de execução em local temporário, nunca comitadas).
