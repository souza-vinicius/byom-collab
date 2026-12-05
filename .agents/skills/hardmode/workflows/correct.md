# Correct (Tornar Erros Recorrentes Impossíveis)

**Quando aplicar:** Quando o operador precisar corrigir agentes repetidamente pelos mesmos erros neste repositório.

Assuma que todo futuro contribuidor é um agente que vê apenas os arquivos que abriu, copia o exemplo mais próximo e pega o caminho mais curto que compila. Projete o repositório para que uma mudança que parece certa olhando um único arquivo seja certa para todo o repositório.

## 1. Minere as classes de erro

Leia commits recentes, reverts, comentários de revisão, arquivos de instrução de agentes e comentários explicando workarounds. Agrupe os erros em classes — um padrão conta como classe quando aconteceu pelo menos duas vezes.

## 2. Corrija no nível mais alto possível

1. **Elimine na arquitetura:** dê um único dono a cada estado e uma única forma suportada para cada tarefa; esconda internos para que o import errado falhe; substitua listas sincronizadas à mão por uma fonte única da verdade; delete código morto e padrões legados que um agente poderia copiar (`../principles/encode-lessons-in-structure.md`).
2. **Enforce com tipos, lint ou CI:** se código errado ainda compila, adicione regra de tipo, lint (cuja mensagem de erro nomeia o substituto exato) ou check de CI. Se o padrão já estiver espalhado no legado, faça o check falhar apenas quando um diff adicionar novas ocorrências.
3. **Teste o comportamento:** corrija ou delete testes que continuam passando quando o comportamento quebra, ou quebram quando apenas internos mudam (`../principles/test-behavior-not-implementation.md`).
4. **Documentação e regras em prosa por último**, apenas para julgamentos não mecanizáveis (ninguém falha build ao ignorar prosa).

## 3. Corrija, prove e mantenha a tabela regra → enforcement

- Corrija as classes mais frequentes agora, um commit por classe, provando cada novo check contra um erro real passado (tem que falhar antes e passar depois). Rode o mesmo comando localmente e no CI.
- Mantenha no arquivo de instruções do repositório uma tabela ligando cada regra ao mecanismo que a garante. Quando uma regra for violada novamente e não tiver trava estrutural, suba-a para código/tipo/lint/teste na mesma mudança; remova a regra da prosa quando o erro se tornar impossível.

**Resposta:** cada classe de erro com sua evidência, o nível escolhido e por que um nível superior não bastava.
