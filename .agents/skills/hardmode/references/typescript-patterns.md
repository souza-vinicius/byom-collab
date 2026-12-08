# Padrões TypeScript (`typescript-patterns`)

Exemplos concretos de código para cada regra em `../workflows/typescript-best-practices.md`. Os princípios subjacentes são independentes de linguagem; consulte `../principles/type-system-discipline.md` e `../principles/boundary-discipline.md`.

## Branded types

Crie marcas nominais em primitivos para que não possam ser trocados por engano. Valide uma única vez na fronteira; o código interno confia no tipo.

```ts
type AgentId = string & { readonly __brand: "AgentId" };

function isAgentId(input: string): input is AgentId {
  return isUUID(input);
}

function parseAgentId(input: string): AgentId {
  if (!isAgentId(input)) throw new Error(`Invalid agent id: ${input}`);
  return input;
}

function focusAgent(id: AgentId): void {
  /* input já foi validado na fronteira */
}
```

Use exatamente o formato `readonly __brand: "X"`; não invente convenções paralelas.

## Uniões discriminadas (`Discriminated unions`)

Modele variantes com um discriminante literal (`kind`, `type` ou `tag`) presente em todas as variantes com valor único, tornando combinações impossíveis irrepresentáveis.

```ts
// Evite: booleano + campos opcionais permitem estados contraditórios.
type DiffState = { loading: boolean; diff?: GitDiff; error?: string };

// Prefira: apenas estados válidos existem.
type DiffState =
  | { kind: "loading" }
  | { kind: "ready"; diff: GitDiff }
  | { kind: "error"; error: string };
```

## Modelagem construtiva (`Constructive modeling`)

Construa o tipo a partir de partes sempre válidas em vez de restringir um tipo frouxo com checagens em runtime.

Lista não vazia via tupla variádica:

```ts
type NonEmpty<T> = [T, ...T[]];

// Evite: T[] exige checagem de tamanho em todo chamador
function pickWinner(entries: string[]): string {
  if (entries.length === 0) throw new Error("no entries");
  return entries[Math.floor(Math.random() * entries.length)];
}

// Prefira: valor vazio não pode existir no tipo
function pickWinner(entries: NonEmpty<string>): string {
  return entries[Math.floor(Math.random() * entries.length)];
}
```

Onde chega um `T[]` comum, estreite uma vez com guard (`const isNonEmpty = <T>(arr: T[]): arr is NonEmpty<T> => arr.length > 0`).

Tamanho par como pares:

```ts
type Pairs<T> = [T, T][];
```

Intervalo temporal como início mais duração:

```ts
// Evite: comentário tentando guardar invariante
type TimeRange = { start: Date; end: Date }; // start <= end

// Prefira: intervalo negativo não pode ser construído; derive o fim quando precisar
type TimeRange = { start: Date; durationMs: number };
```

Mantenha `durationMs` como `number` simples; só aplique marca nominal se um número cru puder ser trocado por duração, não por reflexo.

## Tipo total mais simples (`Simplest total type`)

Não reforce tudo por reflexo. Mantenha `T[]` quando toda operação sobre ele for total:

```ts
const sum = (xs: number[]) => xs.reduce((a, b) => a + b, 0); // [] retorna 0, válido
```

Reforce quando o tipo frouxo obrigar uma mentira no ponto de uso (`!`, `arr[0] as T` ou `throw` "nunca deveria acontecer"):

```ts
// Evite: parcialidade contrabandeada além do compilador
function newestSession(sessions: Session[]): Session {
  return sessions.at(0)!;
}

// Prefira: reforce a entrada; a asserção desaparece
function newestSession(sessions: NonEmpty<Session>): Session {
  return sessions[0];
}
```

Enfraquecer o retorno para `Session | undefined` é a outra assinatura total válida.

## `unknown` em vez de `any`

Todo dado externo (payload RPC, `JSON.parse`, `postMessage`, IPC, arquivo, variáveis de ambiente, resultados de banco) entra sempre como `unknown`. Estreite antes de usar.

```ts
// Evite
function handle(input: any) {
  return input.foo.bar;
}

// Prefira
function handle(input: unknown) {
  if (typeof input === "object" && input !== null && "foo" in input) {
    // estreitado; compilador verifica acesso
  }
}
```

## Schemas antes de guards manuais

Antes de escrever um type guard propriedade por propriedade para dado externo, procure a biblioteca de schema do repositório e os schemas existentes. Deixe um único schema possuir a validação e derive o tipo TypeScript dele; nunca mantenha um schema, uma interface duplicada e um guard que possam divergir.

```ts
import { z } from "zod";

const UserSchema = z.object({
  id: z.string().uuid(),
  role: z.enum(["admin", "member"]),
});

type User = z.infer<typeof UserSchema>;

function parseUser(input: unknown): User {
  return UserSchema.parse(input);
}
```

Use `safeParse` quando falha for um ramo esperado. Não adicione uma nova dependência de schema apenas para um guard; prefira o sistema que a base já confia.

## Sem casts `as`

Todo `as` é um crash potencial em runtime. Faça cast apenas depois de o sistema de tipos verificar a afirmação.

```ts
import { z } from "zod";

// Evite
const user = data as User;

// Evite: guard mentiroso que não checa os campos de User
function isUser(data: unknown): data is User {
  return typeof data === "object" && data !== null && "id" in data;
}

// Prefira
const userSchema = z.object({ id: z.string(), name: z.string() });
type User = z.infer<typeof userSchema>;

function parseUser(data: unknown): User {
  return userSchema.parse(data);
}
```

Quando o tipo vier antes, anote o validador com o tipo que ele prova (`const userSchema: z.ZodType<User> = z.object({ id: z.string(), name: z.string() })`) — se faltar `name`, o compilador rejeita.

Ao refatorar um `as` existente, identifique por que o TypeScript não conseguiu inferir:
- falta discriminante: adicione e migre para união discriminada;
- tipo fonte largo demais (ex.: `Record<string, unknown>`): estreite-o;
- fronteira não tipada: faça parse com o schema dono do formato;
- caso genuinamente inexpressível: use branded type ou `satisfies`.

## Hierarquia de estreitamento (`Narrowing`)

Do melhor ao último recurso:
1. `switch` / `if` de união discriminada;
2. operador `in`;
3. `typeof` / `instanceof`;
4. type guard definido pelo usuário;
5. cast `as` (apenas após validação).

```ts
function area(s: Shape): number {
  if ("radius" in s) return Math.PI * s.radius ** 2; // estreitado para círculo
  return s.width * s.height; // estreitado para retângulo
}
```

## Type guards

Um guard precisa verificar de fato o que afirma. Um guard mentiroso é pior que `as`.

```ts
function isCircle(s: Shape): s is Shape & { kind: "circle" } {
  return s.kind === "circle";
}
```

Prefira estreitamento por discriminante sempre que possível.

## Exaustividade (`Exhaustiveness`)

Nos ramos `default`, atribua o discriminante a uma variável local tipada como `never`:

```ts
// Switch com retorno de valor
function area(s: Shape): number {
  switch (s.kind) {
    case "circle":
      return Math.PI * s.radius ** 2;
    case "rect":
      return s.width * s.height;
    default: {
      const _exhaustive: never = s;
      return _exhaustive;
    }
  }
}

// Switch void
function handle(s: Shape): void {
  switch (s.kind) {
    case "circle":
      drawCircle(s);
      break;
    case "rect":
      drawRect(s);
      break;
    default: {
      const _exhaustive: never = s;
      void _exhaustive;
    }
  }
}
```

## `satisfies` em vez de `as`

`satisfies` valida o valor sem alargar tipos literais:

```ts
// Evite: alarga e perde os tipos literais.
const config = { theme: "dark", cols: 3 } as Config;

// Prefira: valida E preserva os tipos literais.
const config = { theme: "dark", cols: 3 } satisfies Config;
// config.theme é "dark" (literal), não string
```

## Validação de fronteira

Valide uma vez na entrada; confie nos tipos internamente (`../principles/boundary-discipline.md`). Em formatos de rede/wire (proto, JSON-RPC), faça parse com `ignoreUnknownFields` para compatibilidade futura; em JSON persistido, use blob versionado com `try/catch` no parse; nunca revalide no fundo das cadeias de chamada.

## Tipos derivados de schema

Quando um `.proto`, spec OpenAPI, schema GraphQL ou migration já define um formato, derive a partir dos tipos gerados em vez de duplicá-los:

```ts
// Evite: formato duplicado, diverge quando o schema muda.
type CheckSummary = {
  totalCount: number;
  checks: { name: string; status: string }[];
};
function renderChecks(s: CheckSummary) {
  /* ... */
}

// Prefira: derive do tipo gerado pelo schema.
import type { ChecksMessage } from "<generated module>";
function renderChecks(s: Pick<ChecksMessage, "totalCount" | "checks">) {
  /* ... */
}
```

Recorra a `Pick`, `Omit`, `Parameters`, `ReturnType`, `Awaited` e `typeof` antes de declarar uma nova interface.

## Argumentos em objeto

```ts
// Evite: trocar dois argumentos ainda compila.
openFile(uri, {
  startLineNumber: 10,
  startColumn: 1,
  endLineNumber: 10,
  endColumn: 1,
});

// Prefira: independente de ordem e autodocumentado.
openFile({
  uri,
  selection: {
    startLineNumber: 10,
    startColumn: 1,
    endLineNumber: 10,
    endColumn: 1,
  },
});
```

Pule em *hot paths* (render por frame, tokenizers, parsers ou qualquer loop apertado onde o custo de alocação importe).
