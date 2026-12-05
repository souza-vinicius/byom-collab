# Disciplina do Sistema de Tipos (`type-system-discipline`)

**Quando aplicar:** Ao projetar tipos, revisar assinaturas de funções ou escrever código em qualquer linguagem estaticamente tipada.

Faça o compilador rejeitar estados impossíveis, primitivos trocados e variantes não tratadas.

- **Crie tipos semânticos (*branded types*).** Se dois argumentos compartilham o mesmo tipo primitivo (ex.: `string` ou `number`) mas significam coisas diferentes, dê um tipo próprio a cada um. Valide uma única vez na criação.
- **Dado externo não é tipado até passar por parse.** JSON, payloads RPC, argumentos de CLI, config, variáveis de ambiente e linhas de banco passam por uma função de parse na fronteira que devolve o modelo tipado.
- **Derive tipos de schemas autoritativos.** Quando um arquivo de schema é o dono do formato, derive os tipos a partir dele em vez de manter uma cópia manual paralela.
- **Trate variantes de forma exaustiva.** Todo `switch`/match sobre uniões discriminadas deve falhar em compilação se uma nova variante for adicionada sem tratamento.

Para sintaxe e exemplos práticos em TypeScript, consulte `../workflows/typescript-best-practices.md`.
