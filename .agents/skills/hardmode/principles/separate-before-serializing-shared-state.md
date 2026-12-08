# Separar Antes de Serializar Estado Compartilhado (`separate-before-serializing-shared-state`)

**Quando aplicar:** Quando atores concorrentes podem escrever no mesmo arquivo, branch, chave ou objeto de estado.

Elimine o compartilhamento primeiro; serialize estruturalmente apenas quando um único escritor compartilhado for um invariante real.

- Antes de adicionar travas, pergunte se os atores realmente precisam de um único objeto compartilhado ou se estão publicando fatos independentes.
- Por padrão, dê a cada ator seu próprio arquivo, chave, branch ou diretório de estado, e faça a junção (*merge*) apenas no momento da leitura. Dois workers escrevendo cada um seu campo dentro do mesmo `state.json` continuam sendo mutação compartilhada.
- Apenas quando um único alvo de escrita for invariante real, serialize o acesso estruturalmente (lockfile, escritor único, fases sequenciais ou *compare-and-swap*). Instruções em texto não são controle de concorrência, e *"precisamos de um lock"* é um sinal de alerta a investigar primeiro.
