# Guia de Prompts e Receitas (`hardmode`)

Um bom prompt declara a **intenção** e o **critério de pronto verificável**. O playbook do `hardmode` fornece o processo; poucas frases diretas funcionam melhor que especificações longas.

## O que incluir no prompt

- **Objetivo:** o que está quebrado ou o que precisa mudar.
- **Critério de pronto verificável:** algo que possa passar ou falhar (*"melhorar"* ou *"rodar por 1 hora"* não são critérios).
- **Prova esperada:** peça a saída real do comando, screenshot/vídeo do fluxo, valor salvo em banco ou métrica antes e depois.
- **O que você já sabe:** sintoma, passo de reprodução, log ou link de PR/issue para poupar busca.
- **Restrições reais:** *"reproduza primeiro"*, *"não edite código ainda"*, *"zero mudança de comportamento"* ou *"mostre para revisão antes de aplicar"*.

## O que deixar de fora

- **O "como":** diga o resultado esperado e deixe o agente investigar a melhor forma.
- **Lista manual de passos ou skills:** listar workflows na mão costuma pular ou inverter etapas do playbook; cite um workflow apenas quando quiser forçar uma escolha específica.
- **Sua teoria da causa** antes de o agente reformular o problema (chutes precoces enviesam a busca).

## Receitas prontas para copiar

Adapte caminhos, símbolos e critérios de pronto reais do seu projeto.

### Entender e alinhar
- `Use o hardmode: leia este tópico/issue e reformule o problema real com suas palavras antes de propor solução.` (`workflows/in-your-own-words.md`)
- `Aplique workflows/sharpen.md neste prompt antes de executar: <rascunho>.`
- `Aplique workflows/reframe.md no que estou construindo: <descrição>.`
- `Use o hardmode para investigar por que <sintoma> acontece. Mostre o que sabemos, os dados usados e suas hipóteses, sem alterar código.` (`playbooks/investigation.md`)
- `Use workflows/how.md para explicar <subsistema> e workflows/why.md para rastrear por que foi desenhado assim.`
- `Use workflows/teach.md para me explicar passo a passo como <fluxo> funciona e quais tradeoffs foram feitos.`
- `Use workflows/recall.md para reconstruir o contexto recente sobre <tópico> e apontar o próximo passo.`
- `Use workflows/catch-up.md para resumir o que mudou desde minha última mensagem e listar o que depende da minha decisão.`

### Construir e corrigir
- **Bug:** `Use o hardmode: <sintoma>. Reproduza primeiro na superfície real, encontre a causa-raiz, corrija e prove antes/depois.` (`playbooks/bug-fix.md`)
- **Bug com teste barato:** `Use o hardmode com TDD: reproduza <bug> com teste falhando primeiro, depois corrija e reexecute.` (`workflows/tdd.md`)
- **Feature:** `Use o hardmode: adicione <comportamento>. Garanta que <saída existente> permaneça idêntica e verifique ambos na prática.` (`playbooks/feature.md`)
- **Refatoração:** `Use o hardmode: consolide <código> em um módulo sem mudar comportamento. Fixe o contrato atual antes e prove equivalência depois.` (`playbooks/refactoring.md`)
- **Performance:** `Use o hardmode: <operação> leva <tempo> em <cenário>. Meça com profile, corrija o gargalo medido e compare antes/depois.` (`playbooks/perf-issue.md`)

### Design e planejamento
- `Use o hardmode para criar 2 ou 3 protótipos descartáveis de <feature> e compará-los lado a lado com evidências.` (`playbooks/prototype.md`)
- `Use o hardmode: desenhe a arquitetura de <feature> antes de implementar e me deixe revisar fronteiras e tipos.` (`workflows/architect.md`)
- `Use o hardmode (arena) para gerar propostas concorrentes para <problema> e sintetizar a melhor solução.` (`workflows/arena.md`)
- `Use o hardmode para quebrar esta migração em um plano multi-PR com unidades verificáveis e critérios de verificação ao vivo.` (`playbooks/multi-phase-plan.md`)

### Revisão, qualidade e entrega
- `Use workflows/interrogate.md na branch atual de forma cética. Não altere código ainda; liste apenas falhas provadas por execução.`
- `Use workflows/blast-radius.md neste diff para identificar o que pode quebrar além dos arquivos tocados e prove com código real.`
- `Use workflows/code-cleanup.md antes de commitar para remover ruído, workarounds e comentários desnecessários.`
- `Use workflows/correct.md para transformar os erros recorrentes deste repositório em travas arquiteturais, tipos, lints ou testes.`
- `Use workflows/no-prose.md em <arquivo/pasta> para eliminar prosa redundante e mover regras para código ou testes.`
- `Use workflows/create-verification-skill.md para gerar uma skill local que execute e prove os fluxos reais deste app.`
- `Use o hardmode para acompanhar o PR <número> com scripts/watch-pr e resolver threads/CI até ficar pronto.` (`playbooks/pr-babysit.md`)
- `Use o hardmode: retome o trabalho desta branch lendo o decision log e o git log sem refazer o que já está provado.` (`playbooks/session-pickup.md`)
- `Use o hardmode em modo autônomo até <critério verificável>. Registre cada iteração em decisions.tsv e pare apenas em ações irreversíveis ou se travar.` (`playbooks/autonomous-run.md`)
