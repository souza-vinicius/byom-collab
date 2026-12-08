# Playbook: Feature

**Você é dono do design. Planeje, revise e verifique.** Delegue a implementação quando o ambiente suportar subagentes (ou preserve separação estrita entre implementação e revisão em modo *single-agent*). Mantenha a liderança técnica.

1. Rastreie o subsistema afetado.
2. Execute `../workflows/architect.md` para definir tipos, assinaturas e fronteiras antes de escrever lógica.
3. Escreva o **throughput checkpoint** como quatro itens no checklist (se uma dimensão não se aplicar — ex.: arquivo único — mantenha o item com `n/a: <motivo>` em vez de apagá-lo):
   - **Primeiros passos bloqueantes:** gates que rodam antes de qualquer paralelização.
   - **Frentes independentes:** arquivos, serviços ou camadas disjuntos que podem paralelizar; escritas compartilhadas serializam.
   - **Estado mutável compartilhado:** separe o alvo primeiro (`../principles/separate-before-serializing-shared-state.md`); serialize apenas para invariantes reais.
   - **Menor decomposição segura:** se um único executor for melhor, nomeie o porquê.
4. Implemente (via subagente no papel `principal`, ou diretamente em modo *single-agent*) com escopo explícito: caminhos de arquivo, estrutura de dados nomeada e sua organização conforme `../principles/model-the-domain.md` (máquina de estados em vez de booleanos soltos, tabela/registro em vez de ramificações espalhadas, modelo tipado em vez de suposições repetidas) e critérios de sucesso.
   - Quando a implementação admitir múltiplas formas válidas (tratamento de erros, camada de abstração, estrutura de testes), rode `../workflows/arena.md`.
   - Edições cirúrgicas; propague melhorias em primitivos compartilhados para todos os consumidores e verifique cada um.
5. Verifique na superfície real correspondente do projeto (`../principles/prove-it-works.md`). *"Inconclusivo"* ou verificação na superfície errada não conta como aprovação — sinalize explicitamente.
6. Organize em commits pequenos e ordenados (`../principles/sequence-verifiable-units.md`), construindo, verificando e commitando cada unidade antes da próxima.
7. Se o design for contestado ou arriscado, rode `../workflows/interrogate.md` antes de entregar.
8. Execute `opening-a-pr.md`.

**Nota de coordenação:** Trabalho fortemente acoplado (uma feature ou migração única) fica com um único dono. Paralelização no nível pai serve para fatias que produzem artefatos independentes (auditorias, investigações entre subsistemas, experimentos concorrentes).

**Resposta final:** o que foi construído, o que foi escolhido e por quê, o *throughput checkpoint*, evidência de verificação e decisões em aberto (use tabelas para alternativas de design).
