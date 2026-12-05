# Minimizar Carga Cognitiva do Leitor (`minimize-reader-load`)

**Quando aplicar:** Ao revisar ou moldar código difícil de rastrear.

Carga do leitor é o esforço necessário para entender o código. Ela tem dois eixos independentes: camadas a percorrer entre a pergunta e a resposta, e estado oculto ou mutável que precisa ficar na cabeça do leitor. Proteja ambos.

- Colapse camadas que apenas repassam chamadas: wrappers com um único chamador, adaptadores sem segunda implementação e métodos *pass-through*. Faça *inline*.
- Encolha o escopo do estado: valores de retorno em vez de mutações, variáveis locais em vez de campos, campos em vez de estado de módulo, estado de módulo em vez de globais. Derive valores em vez de sincronizá-los.
- Declare cada invariante uma única vez na fronteira, não repetido em cada consumidor.

**O teste:** um leitor novo consegue responder *"de onde vem X?"* e *"o que pode alterar X?"* em menos de 30 segundos? Se não, corte camadas ou corte estado.
