# Tornar Operações Idempotentes (`make-operations-idempotent`)

**Quando aplicar:** Ao desenhar comandos, etapas de ciclo de vida ou loops de processamento que rodam sujeitos a falhas, reinícios e retentativas.

Projete toda operação que altera estado para convergir ao estado correto quantas vezes for executada e independentemente de onde a execução anterior parou.

- Derive cada passo a partir do estado que **existe agora**, não do que a execução anterior pretendia fazer. Leia o estado atual, compare com o alvo e aplique apenas a diferença.
- Tudo o que uma execução deixa para trás (lock, arquivo temporário, registro parcial, job reservado) precisa ser reconhecível como obsoleto (*stale*) pela execução seguinte, por evidência válida em qualquer ponto de queda. Escreva em caminho temporário e mova atomicamente (*rename*) para o destino.

**O teste:** o que acontece se isto rodar duas vezes? E se a execução anterior cair em qualquer linha? Se a resposta depender de resquícios deixados para trás, adicione um passo de reconciliação.
