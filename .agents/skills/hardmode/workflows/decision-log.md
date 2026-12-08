# Decision Log (Trilha Auditável de Decisões)

**Quando aplicar:** Em execuções longas, iterativas, multifase ou não supervisionadas — sempre que um humano precisar revisar e confiar no caminho percorrido depois de se ausentar.

Mantenha **um único log canônico** em formato TSV (uma linha por decisão, células sempre em uma única linha, evidência como ponteiro verificável, nunca prosa).

## Formato das 6 colunas

```text
ts	phase	decision	why	evidence	result
```

- **`ts`**: timestamp ISO-8601 UTC.
- **`phase`**: fase ou workstream (use `start` exclusivamente ao retomar um log já iniciado por outra execução).
- **`decision`**: o que foi escolhido ou feito, em uma linha.
- **`why`**: a razão em linguagem direta (se um princípio guiou a escolha, diga o motivo concretamente, sem jargão).
- **`evidence`**: ponteiro verificável (`commit SHA`, número de PR, `arquivo:linha`, caminho de trace/screenshot/relatório). Nunca um parágrafo.
- **`result`**: estado ou veredito (`tests green`, `reverted`, `pixel-diff 0`, `INCONCLUSIVE`, `open`).

Exemplo concreto de tom direto e verificável (o padrão que um revisor lê de relance):

```text
ts	phase	decision	why	evidence	result
2026-05-24T09:02:00Z	frame	contamos o escopo antes: cerca de 100 componentes e ~75 horas	queríamos saber o tamanho real antes de iniciar execução longa	commit 3a9f1c2	achamos 5 pontos para resolver antes de começar
2026-05-24T09:40:00Z	harness	capturamos screenshots da versão antiga antes de editar qualquer arquivo	para comparar antigo vs. novo e pegar qualquer regressão visual	scripts/snapshot.sh, baseline/	salvos 120 screenshots de referência
2026-05-24T11:15:00Z	widget	movemos os estilos do widget sem alterar a aparência	manter a mudança pequena e o resultado idêntico	commit 7c21e0a, pixel-diff 0	visual idêntico, testes verdes
2026-05-24T12:30:00Z	widget	descartamos a entrega de um subagente porque os screenshots estavam em branco	conferimos os arquivos reais em vez de confiar no autorrelato	worktree reset	revertido, reforçamos as instruções para a próxima tentativa
```

## Como registrar uma linha

Use o script determinístico `../scripts/log.sh`:

```bash
<caminho-da-skill>/scripts/log.sh <logfile> <phase> <decision> <why> <evidence> <result>
```

O script carimba `ts`, grava o cabeçalho no primeiro uso com `>>` (nunca trunca), remove `\t`/`\n`/`\r` das células e protege contra *formula injection* em planilhas prefixando com `'` valores iniciados por `=`, `+`, `-` ou `@`. Um `printf` manual também funciona, desde que aplique exatamente essa sanitização para entradas externas ou geradas.

- **O que registrar:** bifurcações escolhidas, unidades concluídas + resultado de verificação, pivôs/reverts com gatilho, bloqueios encontrados, gates corrigidos e uma linha por iteração de loop. Pule ações triviais e óbvias.
- **Escrita em linguagem limpa:** aplique `prose-cleanup.md` ao texto das células (nada de jargão abstrato ou texto de IA).
- **Definição de execução e retomada (`start`):** uma execução (*run*) é uma conversa contínua de agente (incluindo turnos posteriores e compactações). Uma retomada, substituição ou novo chat inicia uma **nova execução**. Ao escrever em um log que já tem linhas, leia as últimas linhas primeiro: se outra execução escreveu antes, sua primeira linha deve usar `phase = start`, informando o intervalo de `ts` anterior em `decision` e o identificador desta execução em `evidence`. Não use `phase = start` para nada além disso.

## Onde salvar e regras

- Por padrão, mantenha local (fora do git) em `decisions.tsv` no diretório de trabalho ou `.audit/<task-slug>.tsv` quando houver frentes paralelas.
- Comite no PR apenas quando o trabalho for ambicioso o bastante para o revisor precisar da trilha para confiar na entrega (GitHub renderiza TSV como tabela; no terminal, use `column -s$'\t' -t decisions.tsv`).
- **Append-only:** nunca edite nem apague linhas antigas, mesmo uma linha equivocada. Uma decisão errada recebe uma nova linha que a substitui logicamente.
- Prefira evidências produzidas por scripts comitáveis em vez de checagens manuais descartáveis (`../principles/encode-lessons-in-structure.md`).

## Auditoria no fim da execução

Antes de entregar o resultado:

1. **Auditoria de fidelidade por trechos (*stretches*):** revise cada trecho escrito por **esta** execução (do seu `start` — ou da linha 1 se ela criou o log — até o próximo `start` de outra execução) contra o registro real da sessão (transcript acessível no workspace atual, commits ou artefatos em disco; nunca faça glob fora do workspace atual):
   - Toda linha deve corresponder a uma decisão ou ação real.
   - Todo ponteiro em `evidence` deve resolver e provar o que a linha afirma.
   - Qualquer bifurcação, pivô ou abordagem abandonada que moldou o trabalho e ficou de fora é uma lacuna — adicione-a.
   - **Corrija o log, não a história:** se encontrar linha sem lastro real ou com evidência errada, não edite nem remova — adicione uma nova linha que a substitua declarando o que realmente aconteceu. Se o trabalho atual provar que uma linha de trecho anterior está errada, substitua-a da mesma forma.
2. **Revisão independente da trilha:**
   - **Com subagentes:** inicie um revisor independente (de outro fornecedor/modelo se o ambiente suportar — auto-revisão não substitui) para ler o TSV e o histórico/diff e sinalizar: decisões com evidência fraca, verificações puladas ou sem prova, escolhas arriscadas em retrospecto (prematuras, escopo inflado, remendos em sintoma) e lacunas fáceis de perder numa leitura rápida.
   - **Degradação graciosa (single-agent):** faça uma passagem crítica explícita verificando os mesmos 4 itens e registre que a revisão ocorreu na mesma sessão.
3. **Seção `## Atenção` obrigatória na resposta final:** toda resposta de execução com trilha termina com `## Atenção`. Abra com uma linha nomeando o revisor/modelo (`revisado por <modelo>` ou `autoauditoria nesta sessão (single-agent)`) e liste cada alerta apontando linhas ou momentos específicos. `"Nenhum alerta"` é um valor válido; **omitir quem revisou não é válido**.
