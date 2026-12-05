# Instruções para Agentes no Repositório

## Inicialização Obrigatória (`hardmode`)

**Sempre carregue e aplique a skill `hardmode` no início de cada sessão**, antes de iniciar qualquer tarefa de análise, código, depuração ou revisão:

1. Leia [`.agents/skills/hardmode/SKILL.md`](.agents/skills/hardmode/SKILL.md) — orquestrador raiz com regras inegociáveis, papéis, degradação graciosa e índices de playbooks/workflows.
2. Tenha à mão o contrato universal do subagente em [`.agents/skills/hardmode/worker.md`](.agents/skills/hardmode/worker.md): ao iniciar qualquer subagente, a primeira linha do kickoff deve ser `Leia <caminho-absoluto>/worker.md antes de qualquer outra ação.`
3. Use sempre o **modelo em execução na sessão atual** para todos os papéis (`principal`, `worker-rápido`, `painel-diverso`). O `hardmode` é agnóstico de agente e não tem arquivos de harness nem config de modelos — não procure por `.agents/pstack-models.md` nem `references/harness/`.

### Como o hardmode se organiza

| Camada | Caminho | Papel |
| :--- | :--- | :--- |
| Orquestrador | [`.agents/skills/hardmode/SKILL.md`](.agents/skills/hardmode/SKILL.md) | Regras inegociáveis, classificação da tarefa, índices |
| Playbooks (18) | [`.agents/skills/hardmode/playbooks/`](.agents/skills/hardmode/playbooks/) | Procedimento obrigatório por tipo de tarefa (`feature`, `bug-fix`, `refactoring`, `investigation`, `opening-a-pr`, `shipping`...) |
| Workflows (31) | [`.agents/skills/hardmode/workflows/`](.agents/skills/hardmode/workflows/) | Fluxos sob demanda (`architect`, `arena`, `swarm`, `tdd`, `code-cleanup`, `blast-radius`, `technical-writing`...) |
| Princípios (24) | [`.agents/skills/hardmode/principles/`](.agents/skills/hardmode/principles/) | Princípios lidos sob demanda quando aplicáveis à tarefa |
| Referências | [`.agents/skills/hardmode/references/`](.agents/skills/hardmode/references/) | Template de feature map, receitas de prompts, padrões TypeScript |

Regras que valem do primeiro minuto da sessão:

- **Classifique a tarefa** em um dos playbooks do `SKILL.md` e copie seus passos para o checklist antes de começar.
- **Princípios:** leia o arquivo completo em `principles/<slug>.md` sempre que um princípio se aplicar; cite no relatório final apenas os efetivamente lidos, indicando qual decisão cada um alterou.
- **Sem subagentes neste ambiente:** execute as fases do playbook sequencialmente, preservando a separação de papéis — ao terminar a implementação, faça uma passagem explícita de revisão adversarial tratando o diff como se fosse de outro autor. Ferramenta auxiliar ausente não é motivo para marcar gate de verificação como aprovado (`PASS`); registre `INCONCLUSIVE` / `NÃO VERIFICADO` (`prove-it-works`).
- **Autonomia:** trabalho reversível (ler arquivos, rodar testes, ajustar código local) não espera permissão. Pare antes de ações irreversíveis: `force-push` em branch compartilhada, deploys, deleção permanente de dados, mensagens externas.
- **Estilo:** PT-BR claro, frases curtas e declarativas. Comece pelo que mudou. Toda afirmação técnica com evidência (arquivo/linha, comando/saída) ou rótulo explícito (`medido`, `inferido`, `hipótese`).

### Alterações na própria skill

Após qualquer mudança em `.agents/skills/hardmode/`, valide:

```bash
.agents/skills/hardmode/scripts/validate-hardmode.sh
```

## Skills Auxiliares deste Repositório

- **`okf-open-knowledge-format`** — obrigatória sempre que ler, criar ou atualizar documentos em `docs/` (ver seção abaixo).
- **`tui-design`** — consulte [`.agents/skills/tui-design/SKILL.md`](.agents/skills/tui-design/SKILL.md) ao trabalhar na TUI (`src/byom/tui.py`): padrões de terminal, layout e interação (Rich/Textual).

## Manutenção da Base de Conhecimento (`docs/`)

Este repositório utiliza `docs/` como uma base de conhecimento no formato **Open Knowledge Format (OKF v0.2)**. Siga a skill `okf-open-knowledge-format` em `.agents/skills/okf-open-knowledge-format/SKILL.md` sempre que ler, criar ou atualizar documentos da base de conhecimento.

### Quando Atualizar `docs/`

Mantenha `docs/` sincronizada sempre que alterar ou adicionar:
- Arquitetura, módulos ou ciclo de vida do worker (`src/byom/`, `worker/`)
- Catálogos de GPUs/modelos, regras de quantização ou lógica de cálculo de VRAM (`src/byom/catalog.py`)
- Comandos de CLI, flags, interface interativa (TUI) ou esquemas de configuração (`config.toml`, `state.json`)
- Runbooks operacionais, procedimentos de solução de problemas ou decisões de design

### Regras OKF a Seguir

1. **Um conceito por arquivo**: cada arquivo `.md` em `docs/` (exceto os arquivos reservados `index.md` e `log.md`) representa um único conceito e DEVE ter frontmatter YAML válido com um campo `type` não vazio.
2. **Frontmatter recomendado**: inclua `title`, `description`, `tags`, `status` (`draft` | `stable` | `deprecated`), `generated` (`{ by: <ator>, at: <ISO8601> }`) e `sources` (com referências relativas ao bundle ou ao repositório e notas de rodapé quando aplicável).
3. **Referências cruzadas**: use links Markdown padrão. Prefira caminhos relativos ao bundle começando com `/` (ex.: `[Catálogo de GPUs](/catalog/gpus.md)`) para que os links continuem válidos caso arquivos sejam movidos.
4. **Divulgação progressiva (`index.md`)**: mantenha `docs/index.md` (e eventuais arquivos `index.md` em subdiretórios) atualizado com links e descrições de uma linha para cada conceito. Arquivos `index.md` de subdiretórios NÃO devem ter frontmatter; apenas o `docs/index.md` raiz pode declarar `okf_version: "0.2"` (quando compatível com o validador).
5. **Histórico de alterações (`log.md`)**: registre adições, atualizações ou descontinuações em `docs/log.md` sob títulos de data ISO 8601 (`## YYYY-MM-DD`), do mais recente para o mais antigo, sem frontmatter YAML.

### Validação

Após criar ou editar arquivos em `docs/`, valide o bundle:
- Se `okflint` estiver instalado: `okflint validate docs/`
- Caso contrário, execute o validador incluído na skill: `.agents/skills/okf-open-knowledge-format/scripts/validate.sh docs/`
