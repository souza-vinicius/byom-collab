# Taxonomia de risco

Sete categorias para varrer o diff. Percorra todas em ordem; pule só com motivo escrito. Cada categoria traz o que olhar, o sinal típico e a pergunta que fecha o item.

Severidade base por categoria, ajustável pelo alcance real:

| Categoria | Base |
| :--- | :--- |
| Autorização e segurança | `blocker` |
| Dados e persistência | `major` |
| Concorrência e idempotência | `major` |
| Fronteiras e entrada externa | `major` |
| Contrato e compatibilidade | `major` |
| Erro e recuperação | `minor` |
| Teste e comportamento entregue | `minor` |

## 1. Autorização e segurança

**Olhar:** quem pode chamar o novo caminho, onde a checagem roda em relação ao efeito, segredo em log ou URL, query montada por string, upload sem limite.

**Sinal:** checagem depois do `INSERT`; `role` vindo do cliente; `eval`, `exec` ou SQL concatenado com input; token sem verificação de assinatura ou expiração; permissão ampliada por default.

**Fechar com:** "qual requisição forjada passa por este caminho e o que ela alcança?"

## 2. Dados e persistência

**Olhar:** escrita parcial sem transação, mudança de schema sem migração reversível, campo novo sem default, deleção sem escopo, cache invalidado na hora errada.

**Sinal:** `UPDATE`/`DELETE` sem `WHERE`; duas escritas que precisam ser atômicas; migração que assume tabela vazia; `null` tratado como ausência de dado real; serializer que omite campo obrigatório.

**Fechar com:** "se este processo morrer no meio, qual estado fica gravado e quem o lê?"

## 3. Concorrência e idempotência

**Olhar:** duas execuções simultâneas do mesmo handler, retry de rede, job reagendado, lock ausente, leitura-modificação-escrita sem versão.

**Sinal:** `check` seguido de `set` sem atomicidade; contador em memória; retry sem chave de idempotência; `async` sem `await` em efeito colateral; estado compartilhado entre requests.

**Fechar com:** "o que acontece na segunda execução e na execução concorrente?"

## 4. Fronteiras e entrada externa

**Olhar:** parse de payload, headers, query, env, arquivo, resposta de terceiro. Validação no ponto de entrada ou espalhada.

**Sinal:** `JSON.parse` sem try; tipo assumido sem checagem (`as` em dado externo); limite de tamanho ausente; campo opcional usado como obrigatório; confiança em ordem de campos ou encoding.

**Fechar com:** "qual payload mínimo ou malformado chega até a lógica de negócio?"

## 5. Contrato e compatibilidade

**Olhar:** assinatura pública, formato de resposta, enum, evento, coluna lida por outro serviço, cliente antigo na mesma base.

**Sinal:** campo removido ou renomeado sem alias; default novo que muda resposta; erro que vira outro status; migração que exige deploy simultâneo de dois serviços.

**Fechar com:** "quem consome isso fora deste repositório e o que quebra no deploy parcial?"

## 6. Erro e recuperação

**Olhar:** catch vazio, erro convertido em sucesso, timeout sem limite, fallback silencioso, log sem contexto, estado inconsistente após falha.

**Sinal:** `catch {}`; retorno `[]` ou `null` no lugar de erro; `retry` infinito; mensagem sem id ou correlação; falha de limpeza que deixa recurso aberto.

**Fechar com:** "como o operador descobre que isso falhou e o que ele faz?"

## 7. Teste e comportamento entregue

**Olhar:** o teste falha se o comportamento quebrar? Exercita o caminho real ou mocka o ponto de falha? O diff entrega o que a descrição promete?

**Sinal:** teste que só verifica chamada de mock; snapshot que aceita qualquer saída; caso de erro ausente; assert sobre implementação interna; feature descrita sem código correspondente; campo calculado mas nunca lido.

**Fechar com:** "quebre a linha central de propósito. Qual teste fica vermelho?"

## Uso

Cite a categoria no achado quando ela não for óbvia pelo título. Categoria com "nada encontrado" não vira parágrafo: entra na lista do que foi checado no veredito. Risco fora destas sete categorias ainda é achado se tiver comportamento, impacto e prova.
