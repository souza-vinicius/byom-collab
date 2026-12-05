# Manter Verificação Formal Alinhada ao Código (`maintain-formal-verification-skill`)

**Quando aplicar:** Quando código coberto por uma skill de verificação formal (`create-formal-verification-skill.md`) mudou desde o último `sync commit` — por merges, edições feitas sem usar a skill ou drift acumulado ao longo de vários commits.

Uma checagem formal prova uma propriedade daquilo que ela descreve. Quando o código muda e a verificação não, a checagem pode continuar passando enquanto descreve um código que não existe mais. **Esse passe falso é o caso mais perigoso, porque parece uma prova.**

## Resultados possíveis (declare um resultado por checagem)

- **`in sync`:** nenhuma mudança desde o último `sync commit` altera o que a checagem descreve, e a checagem passa.
- **`updated`:** o código mudou, a verificação agora descreve o código novo e a checagem passa.
- **`bug`:** a verificação descreve o código atual e o código viola a propriedade. Isso é um achado sobre o código, não drift.
- **`blocked`:** a checagem não pôde ser alinhada ou executada. Diga exatamente por quê.

Uma checagem pode ser **simultaneamente `updated` e `bug`**: a atualização faz a verificação descrever o código atual novamente e, então, a propriedade falha sobre ele.

## Escopo de edição

Edite **apenas** a verificação: modelos, harnesses, arquivos de propriedade e a própria skill de verificação. Nunca edite código de produto durante esta execução salvo se o usuário pedir. Quando uma propriedade falhar no código atual, nunca enfraqueça a propriedade ou o modelo para fazer passar — reporte a falha. Coloque atualizações na verificação em uma mudança própria, separada de qualquer fix no produto.

## Passos

1. **Localize as checagens:** uma skill de verificação pode não ter nome fixo, então localize-a pelo que faz (skill local do projeto que roda model checker, prover ou verificador contra código nomeado). Leia todas ou a nomeada pelo usuário. Colete: propriedade, código coberto, limites/premissas, comando e `sync commit` (se ausente, use o último commit que tocou os arquivos de verificação e informe isso). Se não existir nenhuma skill, pare e aponte para `create-formal-verification-skill.md`.
2. **Execute como está:** rode cada checagem uma vez antes de alterar qualquer coisa e registre o resultado. Um passe aqui não prova que o código atual está correto — prova apenas que a descrição antiga ainda vale. Não classifique uma falha como drift ou bug até o passo 5.
3. **Leia cada mudança no código coberto** do `sync commit` até o commit atual, lendo cada mensagem de commit. Procure também código que mudou de lugar (função coberta renomeada, dividida ou movida para outro arquivo continua coberta) e código novo que toca o mesmo estado guardado pela checagem (ex.: nova função escrevendo os mesmos campos). Classifique cada mudança:
   - *Sem efeito:* formatação, comentários ou caminhos não cobertos (confirme no modelo ou harness, não apenas pela mensagem de commit).
   - *A verificação não descreve mais o código:* um passo atômico virou dois, ramo adicionado/removido, checagem movida, novo caminho atinge estado guardado ou valor mudou de faixa → atualize modelo ou harness.
   - *A promessa mudou de propósito:* doc comment, testes, changelog ou mensagem de commit trazem evidência de que é intencional → atualize a propriedade e cite a evidência.
   - *A promessa pode estar quebrada:* o código mudou e não há evidência de mudança de intenção → trate eventual falha como candidata a bug.
4. **Atualize a partir do código, nunca do resultado:** ajuste modelo ou harness olhando apenas para o código atual antes de reexecutar, mantendo passos atômicos do código como passos atômicos na verificação. Só altere uma propriedade por mudança intencional de promessa (registrando redação antiga, redação nova e evidência). Mantenha os limites originais salvo se o código os invalidou; se precisar reduzir algum limite, declare no relatório.
5. **Reexecute e julgue cada resultado:**
   - **Passou:** a checagem pode agora passar sobre uma descrição que perdeu a capacidade de falhar. Quebre o código novo do modo que a propriedade protege (ex.: removendo uma nova checagem ou reordenando um passo) e confirme que a checagem pega a quebra antes de reverter o teste temporário.
   - **Falhou:** reproduza o contraexemplo contra o código real passo a passo. Se algum passo não puder acontecer no código, a verificação está errada — corrija-a e explique o erro de modelagem. Se todos os passos puderem acontecer, é um **bug**: nomeie o commit que o introduziu, conte o contraexemplo como sequência de passos nas palavras do código e descreva o impacto em uma frase (anexe reprodução barata no relatório sem commitá-la no produto).
6. **Atualize a skill de verificação:** atualize código coberto, comandos, limites, premissas e avance o `sync commit` para o commit verificado. **Nunca avance o `sync commit` de uma checagem `blocked`**, e informe isso no relatório. Em seguida, execute a skill uma vez como o próximo agente faria para confirmar que os passos funcionam.

**Relatório:** para cada checagem, informe o resultado e commits lidos; o que mudou na verificação e por quê; resultado da reexecução + a quebra usada para provar que a checagem ainda falha; cada bug em linguagem simples (passos do contraexemplo, impacto, commit introdutor); e o que a verificação ainda não cobre (incluindo código novo descoberto). **Diga explicitamente quando uma checagem que passava antes de você atualizar passou a falhar depois, declarando que o passe antigo ocorria sobre uma descrição obsoleta (*stale description*).**
