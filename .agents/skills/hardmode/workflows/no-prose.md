# No Prose (Cortar Bloat de Markdown para Agentes)

**Quando aplicar:** Para auditar arquivos de instrução voltados a agentes (`AGENTS.md`, `CLAUDE.md`, regras locais, skills e docs de arquitetura), trocar regras mecanizáveis por código/tipos/lints/testes e eliminar texto morto que não passa em ablação cega.

O escopo padrão é a raiz do repositório ou os diretórios e arquivos informados pelo operador.

## 1. Inventariar e classificar

Liste todo arquivo não estruturado voltado a agentes no escopo (registrando o tamanho em bytes de cada arquivo e o total antes e depois em auditorias multi-arquivo). Classifique cada **afirmação individual** (não apenas arquivos inteiros) em:
- já repetida por código ou tipos;
- mecanicamente aplicável (pode virar tipo, lint ou teste);
- julgamento irredutível.

## 2. Enforçar primeiro e deletar prosa morta

Aplique `../principles/encode-lessons-in-structure.md` antes de qualquer ablação:
1. Delete afirmações que apenas repetem código, tipos, scripts de build ou regras que um linter/compilador já garante.
2. Converta regras mecanizáveis restantes em tipos, APIs tipadas, lints (cuja mensagem de erro nomeia a substituição) ou testes; prove que cada novo check falha em uma violação real e **delete** a prosa substituída por completo (nunca deixe prosa duplicada ao lado do check).
3. Nunca delete regras operacionais, de runtime ou de segurança baseando-se em esboço especulativo para código que você não inspecionou ou editou. Mantenha guardrails operacionais, de risco e política até existir código real aprovado na verificação.
4. Enxugue arquivos sempre carregados na raiz (`AGENTS.md`, `CLAUDE.md`) para conter apenas sobreviventes concisos que nenhuma checagem automática pega; mova julgamentos específicos de tarefa para skills sob demanda ou regras por caminho de arquivo.

Se zero prosa sobreviver ao Passo 2 — ou ao revisar um único arquivo curto cujos únicos sobreviventes sejam guardrails operacionais concisos não codificáveis — pare aqui e responda de forma concisa sem cerimônia de ablação ou contagem de bytes. Quando o chamador pediu apenas auditoria e houve poda em múltiplos docs, feche com um ponteiro breve para o Passo 3 para a prosa sobrevivente em vez de inflar a resposta com um plano não executado.

## 3. Ablação cega da prosa sobrevivente

Quando restar prosa substancial a justificar, siga `../playbooks/eval.md`:
1. Escolha 1 ou 2 tarefas representativas do repositório, cada uma com rubrica objetiva e testes automáticos de estresse ou sonda (*probe*).
2. Pré-registre a regra de corte antes de rodar qualquer braço (ex.: descartar o conjunto maior de texto se sua mediana não superar o menor em pelo menos 2 pontos sem regressões nos probes).
3. Execute 3 réplicas isoladas por condição sobre commits limpos que diferem apenas no texto em teste:
   - **Condição A:** instruções e skills completas atuais;
   - **Condição B:** apenas instruções de domínio;
   - **Condição C:** instruções mínimas na raiz, com zero skills e zero docs extras.
4. Audite o registro bruto de execução de cada rodada para verificar leituras reais e vazamentos: **distinga explicitamente arquivos que o agente realmente abriu dos arquivos que apenas estavam carregados no system prompt**, e sinalize qualquer leitura cruzada de histórico git, branches irmãs ou outras execuções.
5. Avalie apenas diffs e artefatos construídos de forma cega: **remova nomes de branch, SHAs de commit e notas de agente antes de avaliar**. Pontue com testes automatizados de probe mais um juiz de modelo/fornecedor separado (alternando a ordem em comparações em pares).

## 4. Reportar, cortar pela régua e codificar falhas

1. Entregue o **scorecard** comparando as Condições A, B e C com **medianas, dispersão entre réplicas, taxas de aprovação nos probes e tamanhos em bytes antes e depois**.
2. Liste todo documento e skill que **nunca foi aberto**, todo vazamento ou defeito de cegamento encontrado nos registros/artefatos, e cada caso onde texto extra ajudou ou prejudicou.
3. Delete todo doc, regra ou skill que falhar na régua de corte pré-registrada (nunca racionalize manter prosa que não atingiu a barra).
4. Converta todo modo de falha recorrente observado entre réplicas em teste, tipo ou lint em vez de adicionar nova prosa.
