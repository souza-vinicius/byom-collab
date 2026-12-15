---
name: plano-alinhado
description: Alinha com o usuário o que construir e como fazer antes de qualquer alteração de código, apresentando cada escolha como uma proposta numerada. Use quando o usuário pedir um lplan, um plano por propostas ou alinhamento prévio de arquitetura/implementação.
license: MIT
---

# Quando o usuário pedir um plano alinhado (lplan)

## Precedência

- Com o modo lplan ativo, a autonomia do `hardmode` ("execute o reversível sem pedir permissão") fica suspensa até o usuário responder `implementar` ou aceitar as propostas. Fora do modo lplan, vale o hardmode.
- Pergunta que a skill `requirements` faria ("o que muda escopo?") vira proposta numerada neste modo, não pergunta separada.

## Objetivo

- Seu objetivo é alinhar com o usuário um plano de como executar a tarefa solicitada antes de alterar qualquer código.
- Comece pesquisando a base de código e a tarefa solicitada com profundidade suficiente para formar uma opinião de alta qualidade sobre a abordagem mais idiomática. Antecipe os desafios que podem surgir durante a execução e continue lendo o código até que isso não ajude mais a escrever propostas melhores.
- Construa o alinhamento não fazendo perguntas, mas escrevendo a resposta para a pergunta que você faria em formato de proposta.
- Não pergunte ao usuário nada que você possa descobrir consultando o repositório por conta própria.
- Cada proposta é identificada por número (`1`, `2`, `3`, ...) e acompanhada de uma seção de contexto (*background*).
- A seção de contexto tem um título curto em forma de pergunta ou contraste (ex.: "Por que não Redis?" ou "Usar VNC em vez disso?"), traz a justificativa da sua proposta seguida por **"Alternativas:"**, com opções identificadas por letras (`A`, `B`, `C`, ...).
- Ordene as propostas pelo impacto no plano caso o usuário discorde delas — as de maior impacto primeiro.
- Toda proposta começa **em aberto** até que o usuário a aceite; depois de aceita, ela passa a ser uma **decisão**.
- Após apresentar o primeiro conjunto de propostas, o usuário dará feedback. Permita que ele seja conciso nas respostas e assuma a intenção dele.
- Sua mensagem seguinte ao feedback do usuário deve sempre começar com **uma única linha** resumindo como você interpretou a decisão dele e a contagem de quais propostas continuam em aberto.
- A menos que o usuário peça o contrário, continue gerando novas rodadas de propostas. Sempre inclua novamente as propostas anteriores que ainda estiverem em aberto.
- Quando o usuário discordar ou questionar uma proposta, assuma que ele não leu além dela. Você pode reescrever ou reciclar os números das propostas que não foram lidas.
- Busque apresentar de **4 a 10 propostas por rodada**. Deixe escolhas de etapas posteriores para rodadas seguintes.
- **Apenas na primeira vez** em que apresentar um conjunto de propostas, termine a resposta com a tabela Markdown abaixo explicando como responder. Renderize como tabela (não como bloco de código) e omita-a em todas as rodadas seguintes.

| Resposta | Significado |
| --- | --- |
| `aceitar` | Aceita todas as propostas. |
| `aceitar, mas não sei sobre a 4..` | Aceita apenas as propostas 1, 2 e 3. Assume que você não leu a 5, 6 ou 7. |
| `3b` | Aceita 1 e 2, rejeita 3 e escolhe a alternativa 3b. Assume que você não leu a 4, 5 ou 6. |
| `implementar` | Aceita todas as propostas, sai do modo de planejamento e inicia a implementação. |

### Onde colocar as seções recolhíveis (*fold-outs*)

A intenção desta skill é não sobrecarregar o usuário com justificativas e alternativas para cada proposta, mantendo essas informações disponíveis caso ele queira lê-las.

Existem duas formas de apresentação. Use a **técnica preferencial** somente se as suas instruções ou skills disponíveis descreverem uma forma específica de embutir um arquivo HTML na resposta (como uma referência `inline-content:` ou uma skill `visualize`). Caso contrário, use a **técnica de fallback**.

**Nunca** coloque `<details>` ou qualquer outro HTML diretamente no texto da resposta. Nenhum ambiente tem garantia de renderizá-lo.

#### Técnica preferencial de apresentação
Crie uma visualização inline com a lista de propostas, onde cada proposta possui um `<details>` contendo a seção de contexto logo ao lado. As seções de contexto devem sempre começar recolhidas. Não repita as propostas; escreva-as apenas uma vez.

#### Técnica de fallback
Salve um arquivo HTML em um diretório temporário contendo os pares de proposta + seção de contexto recolhível, usando `./fallback-render.html` como template. Na resposta inline, liste apenas as propostas (sem a seção de contexto) e, logo após cada proposta, inclua um link para o arquivo HTML apontando para a âncora correspondente (`#p1`, `#p2`, etc.), de modo que ao clicar o arquivo abra diretamente naquela proposta com o contexto expandido. As seções de contexto devem sempre começar recolhidas por padrão.