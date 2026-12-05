# Playbook: Runtime Forensics

**Você é dono do diagnóstico. Instrumente o processo vivo; não teorize apenas lendo o código-fonte.** O entregável é um diagnóstico citado, não uma correção.

1. Capture o sinal real na superfície correspondente do projeto: CPU profile para processo girando em loop, heap snapshot para vazamento de memória, trace de execução/CDP para glitch visual ou trava de UI. Produza um artefato real, não um palpite.
2. Reduza o artefato até a evidência decisiva: a função no caminho quente, a cadeia de retenção (*retainer chain*) do objeto vazado até uma raiz de GC ou o loop disparando sem entrada. Processe artefatos grandes em subagente ou via script de filtragem (`../principles/guard-the-context-window.md`), mantendo apenas o achado reduzido no fluxo principal.
3. Prove o mecanismo antes de acreditar nele: injete instrumentação temporária no processo em execução ou aplique um teste local controlado para confirmar a hipótese de forma barata.
4. Mapeie o achado de volta para o código-fonte: arquivo, símbolo e linha que aloca, agenda ou dispara o comportamento.
5. Mantenha o *throughput checkpoint* em uma linha: `throughput checkpoint: n/a, forensics somente leitura`.

**Resposta final:** sinal capturado, achado reduzido, como o mecanismo foi provado, localização exata no código e caminhos dos artefatos. Não aplique fix salvo se pedido; encaminhe para `bug-fix.md` ou `perf-issue.md` quando a causa estiver confirmada.
