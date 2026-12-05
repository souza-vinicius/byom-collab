# Playbook: Opening a PR

**Invocado ao final de todo playbook que entrega código.**

1. **Isolamento e limpeza:** trabalhe em uma branch/worktree limpa a partir da branch principal, sem mudanças não relacionadas misturadas. Organize o histórico em commits pequenos, independentes e ordenados (`../principles/sequence-verifiable-units.md`).
2. **Limpeza pré-commit e revisão:** execute `../workflows/code-cleanup.md` sobre o diff antes de finalizar os commits.
3. **Título:** siga Conventional Commits (`tipo(escopo): assunto`), citando o símbolo real quando ele carregar a mudança.
4. **Corpo do PR:** um briefing legível em menos de 1 minuto, com no máximo **40 linhas**, aplicando `../workflows/technical-writing.md` e `../workflows/prose-cleanup.md`, usando exatamente estas seções `##` nesta ordem (omitindo seções vazias):
   - `## Por quê`
   - `## O que mudou`
   - `## Escopo`
   - `## Tradeoffs` *(apenas alternativas rejeitadas que um revisor perguntaria)*
   - `## Raio de Impacto`
   - `## Verificação`
5. **Publicação:** empilhe PRs dependentes apontando para a branch base correta. Abra PRs prontos para revisão (sem `--draft`), salvo quando o operador exigir draft explicitamente, usando a CLI da forge disponível (`gh pr create` / `glab mr create`). Abrir um PR não inicia automaticamente `pr-babysit.md`.
