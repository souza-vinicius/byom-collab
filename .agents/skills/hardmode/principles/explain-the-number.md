# Explicar o Número (`explain-the-number`)

**Quando aplicar:** Antes de medir, e antes de confiar, reportar ou agir sobre qualquer número medido (speedup, regressão, throughput, latência ou resultado de eval).

Encontre o que limita o número e descarte a possibilidade de ter medido algo diferente do trabalho que você acha que mediu.

- **Escreva a decisão antes de rodar.** Nomeie o resultado que mudaria a decisão e o piso de ruído (*noise floor*). Pare quando a variação entre execuções for maior do que o efeito observado.
- **Pergunte "por que não o dobro?"** Nomeie o recurso ou caminho de código que limita o resultado com base em profile ou contadores coletados durante a execução. Chute a partir da leitura do código não é limitante.
- **Liste o que mais o número pode estar medindo** (erros, trabalho pulado ou em cache, código que nunca rodou, lado sem tuning, ruído, trecho pequeno demais para importar) e elimine cada possibilidade com evidência.
- **Mantenha a contagem de execuções, a dispersão e o gargalo sempre junto do número.**

Para medições de performance, aplique também `../workflows/benchmark-checklist.md`. Para resultados de eval, verifique se todas as execuções realmente cumpriram a tarefa, se a diferença se mantém entre tentativas/modelos e se o cenário importa.
