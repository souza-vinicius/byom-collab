---
name: software-design
description: "Toma e registra decisões de arquitetura: restrições, opções, tradeoffs, consequências e ADR antes do código."
version: 1.0.0
author: Vinicius Costa
license: MIT
metadata:
  tags: "software-design, architecture, adr, interfaces, data-model"
  related_skills: "hardmode, requirements, code-review"
---

# Software Design

Design é a decisão que fica cara de desfazer. Esta skill cobre o artefato e a disciplina dessa decisão: restrições, opções, escolha, consequência e registro. A exploração do espaço de design não mora aqui; ela usa os workflows do `hardmode`: `architect` para esboçar arquitetura, `arena` para comparar abordagens concorrentes e `interrogate` para design contestado. Não repita esses passos, referencie pelo nome.

## Quando usar

- Feature nova que cruza módulos, serviços ou times.
- Escolha de tecnologia, persistência, protocolo, fila ou formato de dados.
- Mudança de contrato público: API, schema, evento, CLI.
- Decisão que alguém vai questionar em três meses ("por que assim?").
- Design contestado ou de alto risco, que pede `interrogate` antes de fechar.
- Revisão de design de outra pessoa, antes do merge.

Não use para refactor local sem mudança de contrato, correção de bug com causa clara ou ajuste de nomenclatura. Nesses casos a decisão é barata e o registro é uma linha no `decision-log`.

## Regras duras

1. **Restrição antes de opção.** Escreva prazo, time, stack existente, volume, latência, custo e compliance antes de listar alternativas. Sem restrição, a escolha é gosto pessoal com verniz técnico.
2. **Dado antes de módulo.** Nomeie a estrutura de dados principal, suas identidades, cardinalidades e invariantes antes de desenhar camadas. Módulo desenhado sobre dado errado é retrabalho garantido.
3. **Duas opções reais no mínimo.** Cada uma com o tradeoff que compra e o que torna difícil. Opção única é justificativa retroativa, não design. "Não fazer nada" conta como opção quando for viável.
4. **Toda decisão tem dono, data e consequência.** Quem decidiu, quando, o que fica mais fácil e o que fica mais difícil. Consequência sem a parte ruim é marketing.
5. **Separe reversível de irreversível.** Decisão barata de mudar se resolve em uma linha e segue. Decisão irreversível, ou cara de reverter, ganha ADR, revisão e tempo.
6. **Valide na borda, confie no tipo interno.** Parse e validação onde o dado cruza a fronteira (CLI, config, rede, API externa). Regra de negócio em função pura, sem framework, sem revalidar o que o tipo já garante.
7. **Sem abstração especulativa.** Não crie interface, camada ou parâmetro para um chamador hipotético. Uma camada com um único chamador é custo de leitura sem benefício.

## Procedimento

1. **Reformule o problema em uma frase.** Se não couber em uma frase com sujeito e verbo, ainda não é um problema de design, é uma área de interesse.
2. **Colete as restrições e escreva cada uma com número.** "Latência p95 abaixo de 200 ms", "time de 2 pessoas por 3 semanas", "Postgres já é o banco da casa". Restrição sem número não restringe.
3. **Modele o dado.** Entidades, chave de identidade, relação, transição de estado e o que nunca pode acontecer. Só depois desenhe módulos e interfaces.
4. **Liste as opções.** Mínimo duas, incluindo a mais simples que poderia funcionar. Para cada uma: o que resolve bem, o que torna difícil, custo de adoção e custo de saída.
5. **Escolha com critério explícito.** Diga qual restrição pesou mais e por quê. Se o critério não estava nas restrições, volte ao passo 2.
6. **Classifique a reversibilidade.** Se reverter custa menos de um dia, decida e siga. Se custa migração de dados, contrato público ou dinheiro, trate como irreversível e revise.
7. **Rode a revisão de design** (`references/design-review.md`) contra a proposta, antes de escrever código.
8. **Registre o ADR** quando a decisão for irreversível, contestada ou surpreendente para quem chegar depois. Depois siga para `architect` ou implementação.

## O que uma decisão precisa responder

Uma decisão madura responde a estas perguntas, nesta ordem:

- **Problema:** que dor concreta existe hoje, com evidência, não com hipótese.
- **Restrições:** o que não está em discussão e por quê.
- **Opções:** quais foram consideradas de verdade, incluindo a mais simples.
- **Escolha:** qual venceu e qual restrição decidiu o empate.
- **Ganho:** o que fica mais fácil, medido quando possível.
- **Custo:** o que fica mais difícil, mais lento ou impossível.
- **Erro:** qual sinal indicaria que a decisão estava errada e o que fazer então.
- **Saída:** quanto custa migrar para outra opção depois.

Exemplo de tradeoff honesto: "SQLite em vez de Postgres. Ganho: zero operação, deploy de um binário, leitura local rápida. Custo: um escritor por vez, sem replicação, backup é cópia de arquivo. Fica difícil: mais de um processo escrevendo e consulta analítica pesada. Saída: migrar para Postgres custa cerca de uma semana e um adaptador de repositório."

Outro: "Fila de mensagens em vez de cron noturno. Ganho: reprocessamento por item e latência de segundos. Custo: mais um serviço para operar, ordem não garantida, necessidade de idempotência. Fica difícil: depurar um fluxo distribuído sem tracing."

## Design de interface e dado

- **Comece pelos invariantes.** O que o sistema promete nunca deixar acontecer. Exemplo: pedido pago não volta para "aguardando pagamento".
- **Torne estado ilegal irrepresentável.** `status: string` aceita `"pgao"`. Uma união de literais ou enum fechado não. Dois booleanos que precisam andar juntos viram um estado único.
- **Represente ausência com tipo, não com sentinela.** `null`, `""` e `0` significando "não sei" são três bugs esperando. Use opcional explícito ou variante própria.
- **Parse na fronteira, uma vez.** O dado bruto vira tipo de domínio na entrada. Depois disso ninguém revalida, ninguém checa `null` de novo.
- **Interface pequena e no vocabulário do domínio.** Poucos métodos, nomes que o usuário do código reconhece. Erro faz parte do contrato: diga se retorna, lança ou acumula.
- **Regra pura, casca fina.** A função de negócio não conhece HTTP, ORM ou framework. O adaptador só traduz e chama.
- **Operação idempotente quando repetir é normal.** Retry, webhook e job agendado exigem chave de idempotência ou upsert, não sorte.
- **Diagrama só quando explica fluxo ou fronteira.** Um desenho que repete a lista de módulos é decoração e envelhece mal.

## ADR

Todo ADR vive em `docs/adr/NNNN-slug.md`, com número sequencial e slug curto (`0007-fila-sqs-no-pagamento.md`). O arquivo é imutável: mudou de ideia, escreve um novo ADR e marca o antigo como `superseded by 0012`.

Conteúdo: contexto, decisão, alternativas, consequências e status. Curto, uma página, sem ata de reunião. Use `templates/adr.md`.

Não escreva ADR para decisão reversível e barata. Nesse caso, uma linha no `decision-log` do `hardmode` basta. ADR em excesso vira burocracia e ninguém lê.

## Revisão de design

`references/design-review.md` traz 14 perguntas objetivas. Aplique duas vezes: na proposta, antes do código, e no PR, quando o diff revelar o design real.

Pergunta sem resposta é bloqueio, não detalhe. Se a revisão não consegue dizer qual opção foi descartada e por quê, o design ainda não está pronto, mesmo que o código compile.

## Integração com o framework

- **`requirements`** define o problema e as restrições. Sem isso, esta skill inventa restrição.
- **`architect`** esboça duas arquiteturas. Use depois de fixar dado e restrições, não antes.
- **`arena`** compara abordagens concorrentes com implementação real quando o papel não decide.
- **`interrogate`** submete o design a perguntas adversariais quando há contestação ou risco alto.
- **`decision-log`** guarda decisões pequenas e a trilha de trabalho longo.
- **`code-review`** verifica se o código implementado corresponde ao design registrado.

Ordem típica: `requirements` → `software-design` → `architect` → implementação com `tdd` → `code-review`.

## Verificação

Antes de declarar o design pronto, confirme no artefato, não na memória:

- [ ] As restrições estão escritas, com número quando aplicável.
- [ ] A estrutura de dados principal tem nome, identidade e invariantes.
- [ ] Existem pelo menos duas opções, com o que cada uma torna difícil.
- [ ] A escolha cita a restrição que decidiu.
- [ ] As consequências incluem a parte ruim.
- [ ] O ADR existe para decisão irreversível ou contestada, com dono e data.
- [ ] A revisão de design foi respondida e nenhuma pergunta crítica ficou aberta.

"Compila" e "os testes passam" não provam que o design está certo. Provam que a implementação corresponde ao design, certo ou errado.

## Arquivos

- `templates/adr.md`: modelo de ADR em uma página.
- `references/design-review.md`: 14 perguntas de revisão de design.
