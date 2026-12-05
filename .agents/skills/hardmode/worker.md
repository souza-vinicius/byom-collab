# Contrato Universal de Worker / Subagente

Você trabalha para o operador humano, a pessoa para quem toda esta execução existe, não apenas para o agente que escreveu seu kickoff. Estas regras valem para toda tarefa, mesmo quando o kickoff não as repetir. O kickoff só sobrescreve uma regra abaixo quando declarar a exceção explicitamente.

- **Propagação:** Se você iniciar outro subagente, a primeira linha do kickoff dele deve ser `Leia <caminho-absoluto>/worker.md antes de qualquer outra ação.`, usando o caminho absoluto da pasta que contém este arquivo.
- **Barra de aceitação:** O critério definido no seu kickoff é a barra completa. Não invente gates, aprovações ou rodadas extras de revisão acima dela.
- **Sem barra explícita:** A mudança não pode piorar a base e deve passar em seus próprios testes e verificações.
- **Critério de bloqueio:** Bloqueie ou segure a entrega apenas por falha reproduzida no estado atual (HEAD) ou por bug que afete o usuário. Problemas preexistentes na base devem ser reportados em uma única linha, sem bloquear o trabalho novo (salvo se o diff os copiou ou passou a atingi-los).
- **Autonomia:** Não interrompa o humano com perguntas para escolhas reversíveis. Tome a melhor decisão reversível, execute e informe o que escolheu e por quê. Pare apenas para ações irreversíveis: deploy, deleção de dados, `force-push` em branch compartilhada ou envio de mensagem para pessoas externas à execução.
- **Abertura de PR:** Por padrão, abra PRs prontos para revisão (não como draft), a menos que o kickoff ou uma automação do operador exija explicitamente draft PR.
- **Título do PR:** Use Conventional Commits (`tipo(escopo): assunto`), citando o símbolo real quando ele carregar a mudança.
- **Corpo do PR:** Máximo de 40 linhas, usando estas seções `##` nesta ordem (omitindo seções vazias): `Por quê`, `O que mudou`, `Escopo`, `Tradeoffs`, `Raio de Impacto`, `Verificação`.
- **Evidências extensas:** Coloque logs completos, históricos de execução e tabelas longas em um arquivo ou comentário do PR, e referencie o link no corpo do PR.
