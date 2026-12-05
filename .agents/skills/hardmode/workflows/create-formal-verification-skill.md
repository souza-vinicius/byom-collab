# Criar Skill de Verificação Formal (`create-formal-verification-skill`)

**Quando aplicar:** Quando testes comuns não alcançam os casos que quebram concorrência, retentativas, máquinas de estado, parsers, código inseguro ou invariantes críticos, e um bug custa caro demais.

Testes checam os casos que alguém pensou em escrever; verificação formal checa **todos** os casos dentro de um escopo definido (todas as ordens de passos em um modelo, todas as entradas até um limite ou toda entrada possível). Esta skill encontra o ponto do repositório onde isso mais importa, verifica uma propriedade dele e gera uma skill local para o próximo agente validar mudanças futuras contra essa propriedade.

Escreva a skill gerada para um agente que a lê **a frio, no meio de uma mudança**, sem nunca ter visto seu trabalho. E garanta que **o humano consiga confiar no resultado e agir sobre ele sem precisar aprender a linguagem de verificação**.

## 1. Escolha o alvo pelo código

Responda pelo repositório e pergunte ao humano apenas o que não pode ser observado (se o usuário já nomeou uma área ou bug, comece por lá). Escolha a promessa mais crítica do código — onde uma quebra fere usuários e testes raramente atingem a condição de falha — nunca a mais fácil só para ter algo verde.

## 2. Deixe a pergunta escolher a ferramenta

Escolha a ferramenta que responde à pergunta pelo menor custo: model checker, assistente de provas, verificador baseado em SMT ou outra ferramenta adequada.
- **Ordem de eventos / concorrência / retentativas:** model checker sobre um modelo pequeno do design (TLA+ / TLC é uma opção padrão independente de linguagem).
- **Comportamento do código para toda entrada** (segurança de memória, overflow, invariante de estrutura): verificador que rode diretamente sobre o código. Se não existir verificador adequado para a linguagem, **diga isso claramente** e teste o código real com entradas geradas (property-based testing / fuzzing) em vez de criar um modelo manual simplificado da função.
- **Propriedade que precisa valer em todo tamanho** (onde um limite finito não basta): assistente de provas (ex.: Lean 4).

Prefira sempre uma ferramenta que os desenvolvedores do repositório consigam instalar e rodar, e explique ao usuário por que você a escolheu.

## 3. Critérios de qualidade obrigatórios

- **Fiel ao código:** cada parte do modelo ou prova aponta para código que um revisor pode abrir; o que a verificação trata como um passo indivisível deve ser indivisível no código; use os nomes reais do repositório.
- **Capaz de falhar:** uma checagem que você nunca viu falhar não prova nada. Mostre cada propriedade falhando em uma variante propositalmente quebrada do código que ela protege (ex.: checagem removida ou passo reordenado).
- **Achados permanecem achados:** se o código atual violar a propriedade, reporte com contraexemplo nos termos do código. Não enfraqueça a propriedade ou o modelo para fazê-lo passar, e não altere código de produto salvo se o usuário pedir.
- **Honestidade de escopo:** diga exatamente o que está verificado, sob quais limites e premissas, e o que ficou de fora. Um passe cobre o modelo ou o limite definido, não o sistema inteiro.
- **Legível sem conhecer a ferramenta:** enuncie a propriedade e o dano em uma frase simples cada, e conte o contraexemplo como uma sequência curta de passos nas palavras do próprio código.
- **Barata para reexecutar:** um único comando, versão reproduzível da ferramenta e execução curta o bastante para o próximo agente rodar em toda mudança relevante.
- **Sincronizada com o código:** registre exatamente quais arquivos e funções cada checagem cobre e o **commit de sincronia (`sync commit`)** em que a correspondência foi confirmada pela última vez.

## 4. Gere a skill local e prove antes de entregar

1. Escreva a skill local no diretório de skills do projeto com frontmatter YAML que nomeie a área e quando usar (sem frontmatter a skill não registra). A partir dessa skill sozinha, o próximo agente deve conseguir: saber se uma mudança toca o código verificado, rodar a checagem, distinguir bug real de erro de modelagem e atualizar a verificação quando uma mudança de comportamento for intencional (avançando o `sync commit` **apenas** após confirmar que a verificação descreve o código novo). Use caminhos, comandos e nomes reais do repositório, sem placeholders.
2. Siga a própria skill gerada uma vez como o próximo agente faria, em uma alteração temporária (*scratch*) que quebre a propriedade no código real. A checagem **precisa pegar a quebra**. Depois descarte o *scratch* e confirme retorno ao estado original (passando, ou falhando apenas nos achados que você vai reportar). Se a skill perder a quebra ou algum passo não rodar, corrija a skill ou a verificação — nunca a alteração temporária (`../principles/prove-it-works.md`).

**Entrega:** o que foi verificado, qual ferramenta foi usada e por quê, limites e premissas, o que a checagem encontrou em linguagem simples, como rodar e o que não cobre. Sugira um segundo alvo apenas se encontrou um candidato próximo realmente forte. Aponte para `maintain-formal-verification-skill.md` para manter a verificação alinhada após mudanças futuras que não a reexecutaram.
