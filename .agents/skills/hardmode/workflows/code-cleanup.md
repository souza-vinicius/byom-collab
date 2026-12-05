# Code Cleanup (Limpeza Pré-Commit e Auditoria de Comentários)

**Quando aplicar:** Antes de commitar ou abrir PR para revisão. Remove ruído gerado por IA, código morto introduzido no diff, comentários narrativos, workarounds mascarados e supressões indevidas de lint/tipo.

## Escopo

Use os arquivos ou diff informados pelo chamador; caso contrário, use o diff atual contra a branch base (padrão `main`), incluindo a árvore de trabalho. Nunca amplie o escopo para arquivos não tocados.

## Passo 1: Limpeza de ruído no diff

Inspecione todo o diff buscando e removendo:
- Código morto, imports não usados, logs temporários de debug e abstrações criadas para um único chamador (`../principles/minimize-reader-load.md`).
- Guardas defensivas especulativas para estados impossíveis dentro das fronteiras internas (`../principles/boundary-discipline.md`).
- Comentários comentando código antigo ("cadáveres comentados") ou narrando o óbvio linha a linha.

## Passo 2: Auditoria rigorosa de comentários e supressões

Se o ambiente suportar subagentes, delegue esta auditoria somente para identificação/remoção de comentários (proibido alterar lógica de aplicação); em ambiente *single-agent*, faça uma passagem dedicada com postura cética.

### Exceções únicas que sobrevivem (todo o resto é removido)
1. Cabeçalhos legais ou de licença.
2. Comportamento não óbvio imposto por dependência externa, plataforma, fornecedor ou protocolo que **não podemos** alterar — desde que comprovadamente verdadeiro hoje em um caminho ativo (verifique lendo o código próximo e rodando `why.md` se necessário).
3. Diretivas de formatação (`// prettier-ignore`) ou supressões de lint cuja regra seja comprovadamente falha, pedante ou puramente estilística.
4. Doc comments que definem contrato de API pública.
5. Links para issues/RFCs que explicam uma restrição impossível de expressar em código.

### Regras para supressões e justificativas longas
- `eslint-disable`, `@ts-ignore`, `@ts-expect-error` e equivalentes: consulte a regra suprimida. Se ela protege corretude ou segurança, remova a supressão e marque o símbolo culpado como `REFATORAR`.
- Comentários com `"IMPORTANT"`, `"não remover"`, `"arriscado demais"` ou justificativas longas sem exceção comprovada da lista acima são confissões de código confuso ou workaround. Remova o comentário e marque o símbolo como `REFATORAR` (nunca encurte um álibi em vez de corrigir o código).
- Surpresas no **nosso próprio código** não ganham comentário: ganham marcação `REFATORAR` para renomeação, extração, tipagem ou redesenho que torne o comportamento óbvio sem prosa.

## Passo 3: Corrigir causa-raiz dos símbolos `REFATORAR`

- Para correções triviais no escopo (deletar caminho morto, remover parâmetro inútil, usar a API correta), corrija diretamente.
- Se a correção exigir mudança estrutural, rode `architect.md` uma vez para o conjunto aceito antes de implementar.
- Implemente a menor correção de causa-raiz dentro do escopo (`../principles/fix-root-causes.md` e `../principles/redesign-from-first-principles.md`). Se a causa-raiz estiver fora do escopo, aterrisse a menor correção segura no escopo e reporte o restante como trabalho em aberto.

## Passo 4: Restrições declaradas em comentários

Quando um comentário afirmar uma restrição operacional (`"não alterar texto"`, `"avisar time X antes de mudar"`):
- Se for sobre algo externo imutável, mantenha.
- Caso contrário, prefira substituir o comentário pela codificação mais barata no escopo (tipo, checagem em runtime, teste ou regra de lint — `../principles/encode-lessons-in-structure.md`). Se a codificação exigir mudança fora do escopo, reporte a restrição como aberta.

## Relatório

Informe: arquivos tocados, quantidade de comentários removidos, exceções preservadas, símbolos `REFATORAR` corrigidos, restrições codificadas em estrutura e pendências fora de escopo.
