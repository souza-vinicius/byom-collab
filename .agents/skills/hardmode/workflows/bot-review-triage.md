# Triagem Cética de Bots de Revisão (`bot-review-triage`)

**Quando aplicar:** Quando `../playbooks/pr-babysit.md` (ou uma revisão de PR) lidar com comentários de bots de revisão automática ou análise estática. O objetivo não é ignorar bots por padrão, e sim parar de tratar todo comentário como mudança obrigatória de código.

## Rubrica de decisão

Classifique cada thread antes de agir:

- **`corrigir`:** o apontamento identifica um bug plausível de corretude, segurança, privacidade, perda de dados, autenticação, faturamento, migração, idempotência, corrida (*race*) ou comportamento entregue. Corrija no PR dono da mudança, faça push antes de responder e resolva citando o SHA.
- **`descartar`:** o apontamento corresponde a um padrão ruidoso de baixo risco **e** o código/contexto atual prova que não há defeito real. Responda com a prova concreta e resolva a thread.
- **`escalar` (perguntar ao humano):** o apontamento é inédito, de alta severidade, ligado a segurança/privacidade/dados ou genuinamente ambíguo. Pergunte ao usuário em vez de chutar.

Na dúvida, escale. Descartar comentário cosmético ruidoso é barato; deixar passar bug real de dados ou segurança não é.

## Nunca auto-descartar

Mesmo que um PR anterior tenha descartado algo parecido, **não** auto-descarte:
- achados de segurança, privacidade, autenticação, faturamento, retenção de dados, dados de treino ou fronteira de permissão;
- achados de alta severidade;
- achados de migração, schema, idempotência, concorrência e comportamento entre sistemas;
- comentários em que o fix sugerido é pequeno e reduz claramente o risco sem alterar a intenção do produto.

Dados históricos mostram que humanos às vezes descartam comentários de segurança ou fluxo de dados. Trate esses casos como decisão de julgamento do dono, nunca como regra automática da equipe para descartar.

## Formato para novos padrões aprendidos

Registre novos padrões futuros neste formato:

```markdown
### <nome curto do padrão>

- Confiança: candidate | recurring | strong
- Descartar quando: <condições que precisam ser verdadeiras>
- Não descartar quando: <fronteiras de risco>
- Sinal de exemplo: <frases ou contexto de código que identificam o padrão>
- Origem: <URL de PR/comentário ou nota histórica curta>
```

Use `candidate` para 1 ou 2 exemplos. Use `recurring` após múltiplos descartes reais confirmados. Use `strong` apenas quando o padrão for estreito, repetidamente verificado e de baixo risco.

## Padrões recorrentes e sinais calibrados

### 1. Mudanças visuais ou de design system intencionais
- **Confiança:** `candidate`
- **Descartar quando:** descrição do PR, screenshots, revisão de design ou código vizinho deixam a mudança visual explícita, e o bot apenas repete que um padrão visual compartilhado mudou.
- **Não descartar quando:** o apontamento trata de acessibilidade, visibilidade de foco, navegação por teclado, contraste de cores ou contrato de API de componente que o PR não pretendia mudar.
- **Sinal de exemplo:** comentários sobre outline de foco, tamanho de botão, espaçamento ou padrões visuais compartilhados onde o dono responde "intencional".

### 2. Uso em PR superior de uma pilha (*upstack*)
- **Confiança:** `candidate`
- **Descartar quando:** o bot sinaliza um export, componente, helper ou arquivo como nunca usado, e a lista de PRs/diffs da pilha na forge comprova que um PR acima na pilha o utiliza.
- **Não descartar quando:** o PR atual não faz parte de uma pilha, o símbolo é API pública ou o suposto uso superior não pode ser verificado.
- **Sinal de exemplo:** `"Exported component is never used"` com contexto ou resposta do dono indicando uso em PR superior.

### 3. Duplicação temporária durante implementação paralela
- **Confiança:** `candidate`
- **Descartar quando:** o PR duplica intencionalmente uma pequena quantidade de código para manter o caminho novo paralelo a um caminho antigo que está sendo deletado, substituído ou provado.
- **Não descartar quando:** o código duplicado altera segurança, faturamento, acesso a dados, comportamento de API ou quando uma abstração compartilhada duradoura reduziria claramente o risco.
- **Sinal de exemplo:** `"Significant duplication"` ou `"duplicated validation logic"` onde o caminho antigo será deletado ou a duplicação é intencionalmente local.

### 4. Invariante já garantido pelo framework ou componente compartilhado
- **Confiança:** `candidate`
- **Descartar quando:** a preocupação já é garantida por um componente compartilhado, contrato do framework, invariante de tipo ou fonte única da verdade visível no diff atual ou código próximo.
- **Não descartar quando:** o invariante é presumido mas não enforçado, depende de timing ou cruza fronteiras assíncronas/de estado onde valores podem divergir.
- **Sinal de exemplo:** alerta de falta de altura máxima em popover interno quando o popover compartilhado já impõe limites de viewport, ou checagem de nulidade redundante sobre fonte já validada.

### 5. Follow-up declarado pelo dono ou limpeza adiada
- **Confiança:** `candidate`
- **Descartar quando:** o dono do PR declara explicitamente que o ponto é um follow-up conhecido, o comportamento não piora com o PR atual e o comentário não trata de área de alto risco.
- **Não descartar quando:** o agente está agindo sem input do dono, o problema afeta comportamento de produto de média/alta severidade ou adiar faria o merge introduzir uma nova regressão.
- **Sinal de exemplo:** `"I'll worry about that later"` ou `"vamos deletar isso eventualmente"`.

### 6. Comentários auto-retirados ou falso positivo explícito de regra
- **Confiança:** `recurring`
- **Descartar quando:** o corpo do comentário ou uma resposta posterior do próprio bot diz explicitamente que o achado foi retirado, está em conformidade ou é falso positivo, **e** o agente consegue verificar localmente a regra relevante.
- **Não descartar quando:** a única evidência é um humano dizendo `"false positive"` em um item de alto risco sem explicação técnica.
- **Sinal de exemplo:** alerta de regra de nomenclatura cujo próprio corpo afirma que o arquivo já está em conformidade.

### 7. Reimplementações manuais de comportamento nativo do browser (sinal forte: quase sempre `corrigir`)
- **Confiança:** `candidate`
- **Descartar quando:** praticamente nunca. Quando um diff substitui comportamento nativo do browser por equivalente manual (sticky nativo → clones posicionados via JS; scroll nativo → eventos wheel/touch encaminhados manualmente; oclusão por ordem de pintura → máscaras/clip-path), achados de bug lógico contra esse código costumam ser legítimos.
- **Não descartar quando:** o apontamento trata de lacunas de encaminhamento de eventos (`deltaMode` de wheel, pans de touch, scroll-chaining nas bordas, tap slop), divergência entre máscara/clip e hit-testing ou corridas de timing entre callbacks de observer e estado React. Padrão: corrigir.
- **Sinal de exemplo:** `"masks do not affect hit-testing"`, `"overlay blocks wheel scroll"`, `"ignores deltaMode"`, `"runs in the IntersectionObserver callback before React applies state"`.

### 8. Drift em testes de contrato de texto/documentação (verificação barata: rode o teste antes)
- **Confiança:** `candidate`
- **Descartar quando:** nunca pule a verificação em si, pois custa um comando. Quando um PR traz um teste de contrato que fixa prosa ou protocolo (regex sobre documentação ou snapshot de texto) e o bot afirma que *"o teste não bate mais com a doc"*, rode o teste na ponta do PR antes de classificar. Saída vermelha confirma o bug; saída verde é prova concreta para o descarte.
- **Não descartar quando:** não aplicável — este é um atalho de verificação, não um padrão de descarte. Heurísticas de *"passadas repetidas tendem a ser ruído"* falham aqui justamente porque rodadas anteriores de fix costumam editar a prosa fixada pelo teste.
- **Sinal de exemplo:** `"Contract test omits X"` em um PR cujos commits recentes reescreveram a passagem citada.

### 9. Achado de revisão de segurança obsoleto já corrigido depois no mesmo PR
- **Confiança:** `candidate`
- **Descartar quando:** uma revisão automatizada aponta ausência de validação/autorização e a ponta atual do PR já inclui exatamente aquele gate (com testes), normalmente adicionado em commit de endurecimento posterior à execução da revisão.
- **Não descartar quando:** o helper citado é no-op para o principal em discussão, a checagem roda **depois** do efeito colateral que deveria guardar, ou falta cobertura de teste para o principal alegado.
- **Sinal de exemplo:** achado HIGH de `"missing authorization check"` quando o gate exato já é chamado antes do efeito colateral no HEAD atual.

### 10. Alargamento de condição de erro intencionalmente estreita (ex.: `ENOENT`)
- **Confiança:** `candidate`
- **Descartar quando:** o apontamento pede para ampliar uma condição de erro específica (um `errno`, código de erro ou classe de status específico) para um catch-all, e essa especificidade codifica uma distinção real. Exemplo canônico: fallback de dependência restrito a `ENOENT` (*"binário não instalado"* ≠ *"comando rodou e falhou"*). Retentar em qualquer exit não-zero esconderia falhas legítimas (não encontrado, auth expirada, rede) atrás do erro do fallback.
- **Não descartar quando:** a condição estreita perde um erro da **mesma** categoria (outro errno de *"binário inutilizável"* como `EACCES`, ou outra falha de nível de transporte), quando o caminho não tratado perde dados ou deixa estado parcial, ou quando a retentativa é idempotente **e** preserva o erro original.
- **Sinal de exemplo:** `"only retries when X fails with ENOENT … never tries the fallback even when a working Y exists"`.
