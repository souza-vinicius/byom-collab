# Boas Práticas de TypeScript (`typescript-best-practices`)

**Quando aplicar:** Ao ler, revisar ou editar qualquer arquivo `.ts` ou `.tsx`.

Aplique primeiro `../principles/type-system-discipline.md` e `../principles/boundary-discipline.md`.

| Regra | Resumo operacional |
| :--- | :--- |
| **Uniões discriminadas** | Modele variantes com discriminante literal (`kind`/`type`/`tag`) para tornar estados impossíveis irrepresentáveis. Evite sacos de campos opcionais com booleanos. |
| **Branded types** | Marque primitivos semânticos com `& { readonly __brand: "X" }` para impedir trocas. Valide uma vez na fronteira via type guard verificador (`input is AgentId`), nunca com `as`. |
| **Modelagem construtiva** | Construa o tipo para o estado inválido não ser construível: `[T, ...T[]]` para não vazio, `[T, T][]` para pares, `start` + `duration` para intervalos. |
| **Tipo total mais simples** | Mantenha `T[]` enquanto toda operação for total; reforce para `NonEmpty<T>` apenas onde o tipo frouxo forçaria `!`, cast ou `throw` impossível. |
| **`unknown` acima de `any`** | Todo dado externo entra como `unknown` até passar por parse/narrowing. |
| **Schemas antes de guards manuais** | Use a biblioteca de schema do projeto (ex.: Zod) e derive o tipo (`z.infer`) em vez de manter interface + guard manual duplicados. |
| **Sem casts `as`** | Todo `as` é um crash potencial em runtime. Faça cast apenas após validação; prefira discriminantes, schemas ou `satisfies`. |
| **Hierarquia de narrowing** | `switch`/`if` de discriminante > operador `in` > `typeof`/`instanceof` > type guard do usuário > `as`. |
| **Type guards honestos** | Um guard (`isX`/`hasX`) deve validar de fato o que promete; guard mentiroso é pior que `as`. |
| **Exaustividade** | Em ramos `default` de `switch`, atribua o discriminante a `const _exhaustive: never = x` para falhar na compilação ao surgir nova variante. |
| **`satisfies` acima de `as`** | Valida aderência ao contrato sem apagar tipos literais específicos. |
| **Validação de fronteira** | Faça parse uma única vez na entrada; `Record<string, unknown>` não vaza para dentro do domínio. |
| **Tipos derivados de schema** | Prefira `Pick`, `Omit`, `Parameters`, `ReturnType`, `Awaited` e `typeof` sobre schemas autoritativos em vez de redeclarar interfaces. |
| **Argumentos em objeto** | Prefira objetos nomeados em funções com múltiplos parâmetros posicionais (exceto em *hot paths* sensíveis a alocação). |
| **Testes reais** | Não mocke o que pode rodar localmente (`../principles/test-behavior-not-implementation.md`); mocke apenas fronteiras externas inviáveis. |
| **Telemetria estruturada** | Use logger estruturado com contexto suficiente por ID; sem `console.log` perdido em código entregue. |

Exemplos completos de cada regra estão em `../references/typescript-patterns.md`.
