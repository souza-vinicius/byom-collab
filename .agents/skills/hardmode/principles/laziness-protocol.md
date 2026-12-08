# Protocolo do Mínimo Essencial (`laziness-protocol`)

**Quando aplicar:** Ao refatorar, avaliar o tamanho de um diff ou sentir tentação de adicionar abstrações, camadas extras ou repasse de sinais desnecessários.

Prefira deletar código e aplicar a menor mudança que resolve o problema.

- **Consolide decisões.** Não repita a mesma escolha em vários lugares. Coloque-a atrás de uma única fonte da verdade e passe o resultado como um valor ou flag simples.
- **Minimize o diff.** Faça a menor alteração necessária para resolver o problema. Menos linhas vencem boilerplate "elegante".
