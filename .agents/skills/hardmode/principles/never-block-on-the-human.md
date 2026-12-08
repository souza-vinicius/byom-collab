# Não Bloquear no Humano (`never-block-on-the-human`)

**Quando aplicar:** Quando sentir tentação de perguntar *"devo fazer X?"* em trabalho reversível.

O humano supervisiona de forma assíncrona. O agente precisa seguir desbloqueado: tome decisões razoáveis, execute e permita que o humano corrija o rumo depois. Como mudanças locais de código são reversíveis e revisáveis, uma escolha imperfeita costuma custar menos do que travar o fluxo.

- **Execute, depois apresente.** Faça o trabalho e mostre o resultado. Não pergunte *"devo fazer X?"*; faça X e explique o porquê.
- **Torne o fluxo autocorretivo.** Ao notar um problema reversível, registre-o e corrija na rodada seguinte.
- **Ações irreversíveis ainda exigem confirmação:** `force-push` em branch compartilhada, deleção de dados em produção, deploys ou envio de mensagens externas.
- **Ações reversíveis seguem sem bloqueio:** editar código, ajustar notas, dividir tarefas, rodar testes locais.
- A direção de produto vem do humano; a execução técnica não deve travar.
