# Achado de revisão

Um achado = um defeito com uma causa. Sintomas da mesma causa ficam no mesmo item. Preencha os cinco campos; achado sem `arquivo:linha` ou sem ação não entra no relatório.

## Formulário

```markdown
### [severidade] Título com o comportamento, não com a solução
`caminho/arquivo.ext:linha` · provado | lido | hipótese

**Comportamento:** o que o código faz, com o input ou estado que dispara.
**Impacto:** quem quebra, em que condição, com que frequência plausível.
**Ação:** a menor mudança que resolve. Havendo escolha, diga o trade-off em uma linha.
**Prova:** comando, saída, log ou trecho citado. Obrigatório quando o rótulo é `provado`.
```

## Regras de preenchimento

1. **Linha do diff, não do arquivo antigo.** Se a linha mudou depois da revisão, reconfirme no HEAD.
2. **Comportamento em frase observável.** "Retorna 200 com corpo vazio" vale; "tratamento inadequado" não.
3. **Impacto com condição.** "Todo cliente sem `Idempotency-Key`", não "alguns clientes".
4. **Ação executável.** Nomeie função, campo, checagem ou teste. "Refatorar" não é ação.
5. **Prova colada.** Uma linha de comando e a saída relevante, sem parafrasear o resultado.
6. **Hipótese é explícita.** Diga o que falta para virar prova e quem pode fechar a lacuna.

## Exemplo

```markdown
### [blocker] Webhook aceita payload sem verificar assinatura
`src/webhooks/stripe.ts:27` · provado

**Comportamento:** o handler lê `req.body` e processa o evento antes de qualquer
checagem de `stripe-signature`. O middleware de raw body existe, mas não é usado.
**Impacto:** qualquer cliente pode forjar `invoice.paid` e liberar acesso pago.
**Ação:** validar com `stripe.webhooks.constructEvent(rawBody, sig, secret)` e
retornar 400 antes do parse; mover o handler para depois do middleware.
**Prova:** `curl -X POST /webhook -d '{"type":"invoice.paid"}'` retorna 200 e
cria assinatura ativa no banco local.
```

## Exemplo de nit

```markdown
### [nit] `hasAccess` retorna true para usuário anônimo
`src/auth/access.ts:12` · lido

**Comportamento:** `role ?? "viewer"` transforma ausência de sessão em papel com leitura.
**Impacto:** quem chama assume que `false` significa sem sessão. Já existe um `if`
que depende disso em `routes/admin.ts:40`.
**Ação:** retornar `false` quando não há sessão e deixar o default explícito no caller.
**Prova:** leitura de `access.ts:12` e `admin.ts:40`.
```

Nit entra quando o custo é demonstrável. Sem consequência nomeada, não reporte.
