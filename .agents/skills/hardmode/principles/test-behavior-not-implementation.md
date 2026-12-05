# Testar Comportamento, Não Implementação (`test-behavior-not-implementation`)

**Quando aplicar:** Ao escrever, alterar ou decidir se mantém um teste.

Um teste é uma afirmação sobre o que os usuários do código conseguem observar através da sua interface pública: valores de retorno, erros, estado legível de volta e efeitos em sistemas externos. Helpers privados, ordem interna de chamadas e dados intermediários são detalhes de implementação.

Julgue cada teste contra duas edições imaginárias:
- **Quebrar o comportamento** (um valor errado, um efeito pulado ou duplicado): se o teste continua passando, ele não prova nada. Causas comuns: asserção frouxa, valor esperado calculado pelo próprio código testado ou asserção sobre dados fabricados pelo teste.
- **Mudar a implementação interna** preservando todo resultado observável: se o teste falha, ele está acoplado à implementação.

Mantenha testes que pegam a primeira edição e sobrevivem à segunda; reescreva ou delete o restante. Exercite o código pela interface pública com entradas concretas e derive o esperado a partir do requisito. O que um serviço externo recebe é comportamento; uma chamada a um helper interno não é. Emparelhe casos de *"isso nunca acontece"* com um caso em que acontece. Valide o tipo de erro em que os chamadores ramificam, não a frase exata da mensagem.
