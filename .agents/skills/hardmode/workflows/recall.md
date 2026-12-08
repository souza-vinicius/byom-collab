# Recall (Reconstrução de Contexto Recente)

**Quando aplicar:** Antes de iniciar ou retomar trabalho sobre um tópico, quando o usuário pedir *"onde parei?"*, *"o que fiz recentemente em X?"* ou *"reconstrua meu contexto"*. Para retomar uma única execução interrompida específica, use `../playbooks/session-pickup.md`.

Mantenha o foco estrito no tópico pedido e leia apenas o necessário dentro do escopo. Seu contexto vive em dois registros: seu próprio histórico de sessões (o que foi feito e decidido) e o registro compartilhado (controle de versão, issue tracker, canais de relato, docs e rastreadores de erro — onde ficam sintomas persistentes e fixes revertidos).

## Passos

1. **Classifique e roteie:** se o usuário já forneceu a cápsula completa de estado (caminhos, branch, mudança), use-a e pule a mineração.
2. **Trave o escopo antes de buscar e declare-o de volta:** defina a janela temporal (*"recente"* significa últimos 7 dias por padrão), o tópico se nomeado e o workspace ativo (nunca leia históricos de outro projeto sem pedido explícito). **Nunca transforme silenciosamente `"tudo"` em `"últimos N"`.**
3. **Minere o histórico local disponível:**
   - Busque no histórico de sessões do workspace atual (se acessível no ambiente), logs `decisions.tsv` / `.audit/*.tsv` e notas `/tmp/*-resume.md`, ordenando por data real de modificação e fazendo grep do tópico antes de ler (pule ruído óbvio e a sessão atual).
   - Com subagentes, divida por fatias usando o papel `worker-rápido` mantendo logs brutos fora do fluxo principal; em modo *single-agent*, filtre antes de ler (`../principles/guard-the-context-window.md`).
4. **Varra o registro compartilhado** sempre que o tópico nomear uma feature, arquivo, subsistema, área ou bug (isto é padrão, não opcional): consulte histórico git, tracker de issues, PRs ou fontes MCP disponíveis perguntando *"qual o estado atual, o que foi tentado e não se sustentou, e o que usuários ainda reportam?"*. **Resultados nulos são achados** (registre as fontes consultadas). Pule um MCP indisponível avisando explicitamente. Só pule este passo em perguntas puras de atividade sem alvo técnico (*"o que fiz esta semana?"*).
5. **Verifique contra o estado vivo (`git`, `gh`):** confira os PRs, branches e tickets encontrados. Quando a resposta depender do que um agente realmente fez (ferramentas executadas, arquivos lidos, erros), leia o registro completo disponível, não apenas um resumo local.
6. **Monte o brief no contrato abaixo** usando `prose-cleanup.md`, citando achados de sessões pelo identificador/data e achados compartilhados pela fonte (PR #, ID de ticket, permalink ou issue).

## Contrato de saída

- **Cápsula:** no máximo 5 bullets resumindo o que é o trabalho e onde está agora.
- **Frentes (Threads):** uma linha por frente, prefixada com exatamente uma tag: `[merged #N]`, `[open PR #N]`, `[in flight <branch>]`, `[verified, uncommitted]`, `[reverted #N]` ou `[planned, not started]`. Uma frente sem tag ainda não está concluída — portanto rotule-a.
- **Problemas recorrentes:** no máximo 5, incluindo sintomas persistentes e qualquer fix entregue que acabou revertido, para que a próxima tentativa comece de onde a anterior falhou.
- **Próximo movimento:** a única próxima ação concreta mais útil.

Mantenha frentes adjacentes fora salvo se bloquearem esta. **Se Cápsula + Frentes ultrapassarem uma tela, corte detalhes antes de cortar frentes.** Sanitize contexto privado antes de qualquer saída pública.
