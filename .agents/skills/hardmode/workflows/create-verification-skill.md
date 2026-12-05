# Criar Skill Local de Verificação (`create-verification-skill`)

**Quando aplicar:** Quando o projeto não tem uma forma scriptada e reproduzível de subir a aplicação e provar comportamento de ponta a ponta como um usuário real.

Gera uma skill local no diretório de skills do projeto (ex.: `.cursor/skills/verify-<app>/` ou `.claude/skills/verify-<app>/`, conforme o ambiente usado) feita sob medida para ser lida a frio, no meio de uma tarefa, por um agente que nunca viu a aplicação.

## 1. Entreviste o repositório, não o usuário

Responda a partir do código-fonte e pergunte ao humano apenas o que não for observável localmente:
- **Superfície:** o que o usuário realmente toca (web UI, CLI/TUI, desktop, API HTTP, mobile, biblioteca)? Escolha a principal e anote as demais.
- **Execução:** qual o comando documentado do repo para subir localmente (`package.json`, `Makefile`, `README`)? Anote portas, variáveis de ambiente, seeds e autenticação.
- **Condução programática:** prefira harnesses já existentes no repo (Playwright/Cypress, expect/PTY, `curl`, porta de debug). Só depois adote uma receita genérica (browser/CDP para web/Electron, tmux/PTY para CLI/TUI, HTTP direto para serviços).
- **Observação:** quais evidências podem ser capturadas (screenshots, logs de terminal, corpos HTTP, códigos de saída, estado no banco)?
- **Isolamento:** duas instâncias conseguem rodar lado a lado (portas, diretórios de dados, perfis)? Se não, registre na skill gerada a recusa explícita de dirigir instância compartilhada — recusar é melhor que corromper a sessão do usuário.

Se o checkout não compilar ou não subir como está, corrija isso primeiro (ou reporte exatamente o bloqueio) antes de gerar; uma skill escrita contra uma base quebrada ensina passos errados. Quando um asset irrelevante ausente bloquear o startup (ex.: uma pasta estática que a API não serve ou uma config de exemplo), a skill gerada pode criá-lo claramente marcado como **scaffolding de verificação** e removê-lo na limpeza.

## 2. Gere a skill `verify-<app>/SKILL.md`

Crie `SKILL.md` com frontmatter YAML (`name: verify-<app>` e `description` nomeando app, superfície e quando usar — sem frontmatter a skill não registra) contendo estas seções concretas baseadas no que a entrevista encontrou (zero placeholders):
- **Launch:** comando exato para iniciar o app a partir de diretório de dados vazio (incluindo migrations e seed), e sinal real de prontidão (um health check de banco pode passar enquanto scripts de init ainda rodam — pronto significa utilizável, não apenas processo respondendo). Inclua teardown. Para CLI/TUI curta, build único + execução isolada em PTY/tmux.
- **Doctor:** checagem somente leitura (*"vale a pena dirigir esta instância?"* — processo ativo, revisão/build correto, porta nossa, auth válida). O agente roda isto primeiro sempre que algo parecer estranho.
- **Drive:** receita prática com seletores/comandos reais do repo (roles ARIA, `data-testid`, prompts, rotas — evite coordenadas fixas e ordem de Tab).
- **Evidence:** o que capturar e onde salvar. Exija exercer o caminho real do usuário (não setters internos ou endpoints exclusivos de teste), capturar a ação e o estado resultante (não só a tela final), verificar efeitos colaterais persistidos e usar mocks apenas onde uma fronteira de produção já isola o sistema externo. Se houver modo `dry-run` ou de teste, comprove observando o que ele realmente pula (arquivos, rede, git refs) em vez de confiar no nome.
- **Cleanup:** como encerrar apenas as instâncias que a execução iniciou (nunca matar por nome genérico de processo). A limpeza remove instâncias e estado temporário, **nunca** as evidências — os artefatos de prova sobrevivem no caminho nomeado.
- **Helpers:** todo script auxiliar empacotado precisa ser executável (`+x`) e ter sua invocação exata documentada no corpo da skill (helper que exige engenharia reversa não ajuda).

## 3. Semeie o mapa de funcionalidades (`features/`)

Crie `features/README.md` e um arquivo para cada uma das 3–5 principais funcionalidades voltadas ao usuário seguindo exatamente o modelo em `../references/feature-map-template.md`. Se faltarem dados de seed para uma jornada, ela reporta falha e o motivo vai em `Armadilhas (Gotchas)` — nunca enfraqueça a jornada para fazê-la passar. **O mapa é a fonte mantida de verificação do repositório: uma prova que aciona apenas um ponto de entrada conveniente é incompleta quando o mapa lista outros.**

## 4. Prove a skill gerada antes de entregar

Execute suas próprias instruções de ponta a ponta uma vez: `Launch` → `Doctor` → dirigir **uma** funcionalidade mapeada → capturar evidência → `Cleanup` → confirmar que a evidência ainda existe no caminho nomeado (uma limpeza que apaga a prova reprova este passo). Corrija o que falhar, **e execute o cleanup gerado também após toda iteração falha**, para tentativas quebradas não deixarem processos e portas presos. Uma skill nunca executada é rascunho, não entregável. Se provar em um substituto do alvo real (container local em vez de VM limpa), liste cada passo de setup que o substituto fez e o alvo real não terá — esses passos ficam não verificados até rodarem no alvo real.

## 5. Indique a manutenção contínua

Aponte para `maintain-verification-skill.md` para manter o mapa honesto conforme o app evolui. Sugira cadência apenas se perguntarem.
