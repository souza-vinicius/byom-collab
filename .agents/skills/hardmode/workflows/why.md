# Why (Rastreio de Motivação e Histórico)

**Quando aplicar:** Para perguntas *"por que X foi construído assim?"*, *"por que escolhemos Y?"*, justificativas de design, regressões, postmortems ou limiares baseados em dados. Para comportamento atual em runtime, use `how.md`.

## Regras

1. **Responda a partir do registro histórico, não chutando pelo código atual:** leia os commits (`git log -S` / `git log -L` / `git blame`), mensagens de commit, discussões de PR, issues, ADRs e documentos relacionados que introduziram o código e cada mudança posterior.
2. **Cite o que os autores realmente escreveram** (hashes de commit, números de PR/issue, datas e trechos relevantes).
3. **Separe fatos de deduções:** marque explicitamente qualquer inferência própria como `[Inferência]`.
4. **Diga claramente o que o registro não responde:** nunca fabrique intenção histórica quando o rastro estiver ausente ou incompleto.
