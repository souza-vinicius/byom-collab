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

## Arquitetura da Interface

A antiga TUI/Open WebUI/Tkinter GUI foi substituída por uma interface web única em React + TypeScript (`frontend/`, compilada para `src/byom/ui_dist/`) servida pelo FastAPI/uvicorn em [src/byom/server.py](src/byom/server.py) (`127.0.0.1:4173`).

- Em qualquer alteração de pacotes JS em `frontend/`, utilize **exclusivamente** o registro oficial do npm (`https://registry.npmjs.org/`).

## Documentação

O código é a fonte da verdade. Não recrie a base de conhecimento OKF em `docs/`; comportamento se documenta em código, testes e README. ADRs continuam permitidos para decisões irredutíveis.
