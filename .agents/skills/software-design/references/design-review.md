# Revisão de design

14 perguntas objetivas, duas delas de contexto. Aplique na proposta, antes do código, e de novo no PR. Resposta "não" em pergunta marcada com **[bloqueio]** impede seguir para implementação.

## Problema e restrição

1. **[bloqueio]** O problema está escrito em uma frase com evidência concreta, não com hipótese?
2. As restrições têm número quando aplicável (prazo, volume, latência, custo, time)?
3. Alguma restrição listada é na verdade preferência pessoal disfarçada?

## Dados

4. **[bloqueio]** A estrutura de dados principal tem nome, identidade e cardinalidade definidas?
5. Os invariantes estão explícitos e um estado ilegal é impossível de representar no tipo?
6. Ausência, vazio e zero têm representações distintas, sem sentinela ambígua?

## Opções e escolha

7. **[bloqueio]** Existem pelo menos duas opções reais, incluindo a mais simples que poderia funcionar?
8. Cada opção declara o que torna difícil e quanto custa sair dela depois?
9. A escolha cita a restrição que decidiu, em vez de "é mais moderno" ou "todo mundo usa"?

## Fronteiras e interface

10. A validação acontece na borda, e a regra de negócio é função pura sem framework?
11. Existe abstração, camada ou parâmetro criado para um chamador que ainda não existe?

## Consequência e registro

12. **[bloqueio]** A decisão tem dono, data, consequência ruim declarada e sinal de que errou?
13. O ADR existe quando a decisão é irreversível ou contestada, e está em `docs/adr/NNNN-slug.md`?
14. O diagrama, se existe, explica fluxo ou fronteira, e não repete a lista de módulos?

## Como usar o resultado

- Marque cada resposta com `sim`, `não` ou `n/a` e uma linha de justificativa.
- Qualquer **[bloqueio]** em `não`: volte ao procedimento da skill, não ao código.
- Perguntas 7 e 12 costumam falhar juntas. Sem opção alternativa, a consequência ruim não foi pensada.
- Guarde a revisão no PR ou no próprio ADR. Revisão de design sem registro não é evidência.
- Se a revisão for feita por outra pessoa, ela responde as perguntas antes de ler a justificativa do autor. Isso reduz ancoragem.
