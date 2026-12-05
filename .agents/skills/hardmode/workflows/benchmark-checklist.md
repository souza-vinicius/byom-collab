# Benchmark Checklist

**Quando aplicar:** Sempre que você produzir, reportar ou tomar decisão com base em um número de performance (antes/depois de PR, regressão, harness de `hillclimb` ou escolha de biblioteca/configuração). Responda a cada pergunta com evidência de execução, nunca chute baseado em leitura de código.

Para uma estimativa rápida (*ballpark*) pedida pelo usuário, 1 execução basta — mas ainda assim cheque as perguntas **4** e **7** e avise que foi apenas 1 execução. **Escolha entre opções nunca é estimativa rápida.**

## Antes de rodar

- Escreva a afirmação exata que pretende publicar (ex.: *"export está 30% mais rápido no p50 com 60k linhas"*). As 7 perguntas testam essa frase.
- Leia o script de medição: anote o que ele cronometra, conta e ignora.
- Verifique a carga da máquina (`uptime`, `nproc` ou equivalente). Se a máquina estiver ocupada e você não puder isolar o ruído, intercale os lados (A, B, A, B) para ambos sofrerem o mesmo ruído e registre isso no relatório.

## As 7 perguntas obrigatórias

1. **Por que não o dobro? (Gargalo limitante)** — Faça profile em uma execução **separada** (não reportada, pois profilers desaceleram o código). Use CPU por processo (`top`, `pidstat`), profiler da runtime (`node --cpu-prof`, `py-spy`, `perf`), I/O wait ou syscalls (`strace -c`) e mapeie o hotspot ao código-fonte. Observe também o gerador de carga: se ele saturou primeiro, você mediu o gerador.
2. **Os dois lados estavam ajustados (*tuned*)?** — Rode ambos como produção: build release, flags/env de produção, batching/transações, pools de conexão, caches igualmente quentes ou frios, mesmas versões e dados. Se um lado rodou em defaults lentos (commit por linha, build debug, índice ausente), você comparou configurações, não implementações. Ajuste e meça de novo antes de escolher vencedor.
3. **Quebrou limites físicos?** — Faça a aritmética: bytes/s vs. banda de disco/rede, ops/s × custo vs. núcleos, ganho total vs. fatia do trecho alterado (remover algo que custa 10% do tempo gera no máximo ~11% de speedup). Resultado acima do limite físico mediu outra coisa (cache, no-op ou bug).
4. **Deu erro?** — Conte falhas e respostas não-2xx/não-sucesso e verifique se as saídas estão corretas (não apenas presentes). Rejeições costumam ser rápidas; timeouts e retries são lentos. Se o script não conta erros, adicione a contagem.
5. **Reproduz?** — Rode cada lado pelo menos **5 vezes**, alternando (A, B, A, B…) para neutralizar warmup, caches e drift. Reporte **mediana e faixa (min–max)**. Diferença menor que a dispersão entre rodadas não é diferença mensurável. Em casos apertados, use teste estatístico (ex.: rank-sum).
6. **Importa ponta a ponta?** — Ao lado de qualquer microbenchmark, meça o fluxo end-to-end que o usuário espera, com dados e concorrência realistas, e informe o peso do micro no todo. Acelerar infinitamente algo que custa 1% do request melhora no máximo 1%.
7. **O trabalho realmente aconteceu?** — Confirme que o trabalho ocorreu dentro da janela cronometrada: request chegou ao servidor, linhas foram gravadas, bytes foram lidos e o resultado foi consumido. Código lazy (geradores não iterados, promises não aguardadas, código morto eliminado pelo JIT) mede trabalho que nunca rodou.

## Relatório

- Abra com o veredito: `mais rápido`, `mais lento`, `sem diferença mensurável` ou `inconclusivo`.
- Informe: número + unidade, contagem de execuções, faixa (min–max) e gargalo limitante (ex.: *"p50 41 ms → 33 ms, mediana de 7 rodadas por lado, faixa 32–35 ms depois, limitado por parse JSON em 1 core"*).
- Declare `inconclusivo` sempre que reivindicar diferença sem nomear o gargalo, quando um lado rodou sem tuning ou quando não pôde checar as perguntas 4 e 7 — e nomeie a lacuna.
- Em corpo de PR, mantenha um único número principal e coloque rodadas, faixa e profile em artefato/nota linkada.
