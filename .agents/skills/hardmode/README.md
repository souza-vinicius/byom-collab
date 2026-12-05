# hardmode

Skill única, autocontida, em **PT-BR** e **agnóstica de agente de IA** para engenharia de software rigorosa: sem atalhos, sem pular etapas e sem facilitar a própria vida.

## Estrutura

```text
hardmode/
├── SKILL.md           # Orquestrador raiz (regras, papéis, degradação graciosa e índices)
├── worker.md          # Contrato universal injetado em todo subagente/worker
├── principles/        # 24 princípios de engenharia carregados sob demanda
├── workflows/         # 31 workflows especializados (design, revisão, TypeScript, verificação, contexto, melhoria contínua)
├── playbooks/         # 18 playbooks operacionais (feature, bug-fix, refactoring, shipping...)
├── references/        # 3 guias de referência (padrões TS, template de feature map, receitas de prompts)
└── scripts/
    ├── log.sh               # Registrador TSV append-only (anti formula injection)
    ├── validate-hardmode.sh # Validador determinístico da própria skill + testes
    ├── watch-pr             # Monitor determinístico de PRs e pilhas no GitHub (Python stdlib)
    ├── watch_pr/            # Pacote Python e suíte unittest do watch-pr
    └── worktree-audit.sh    # Auditoria somente leitura de git worktrees
```

## Instalação (qualquer agente compatível com skills)

Copie ou crie um symlink da pasta `hardmode/` no diretório de skills do seu agente:

- **Cursor:** `.cursor/skills/hardmode/` (projeto) ou `~/.cursor/skills/hardmode/` (usuário)
- **Claude Code:** `.claude/skills/hardmode/` (projeto) ou `~/.claude/skills/hardmode/` (usuário)
- **Antigravity / Gemini:** `~/.gemini/config/skills/hardmode/` ou pasta de skills do workspace
- **Codex / Windsurf / outros:** basta copiar `hardmode/` para o diretório de skills reconhecido pela ferramenta, ou instruir o agente a ler `hardmode/SKILL.md`.

Para ajuda rápida e receitas de prompts, consulte [`workflows/help.md`](workflows/help.md) e [`references/prompting-and-recipes.md`](references/prompting-and-recipes.md).

## Validação

Após qualquer alteração na skill, execute:

```bash
./scripts/validate-hardmode.sh
```
