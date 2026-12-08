# Aprofundar Prompt (`sharpen`)

**Quando aplicar:** Quando o usuário quiser uma versão mais profunda (não apenas maior) do prompt antes de enviá-lo para execução. **Não execute a tarefa — apenas devolva a análise e o prompt reescrito.**

Antes de reescrever o prompt, faça quatro coisas:
1. Diga o que um profissional sênior dessa área faria aqui que o rascunho atual não está pedindo.
2. Nomeie o material bruto de origem pelo qual ele começaria, em vez de trabalhar sobre resumos já mastigados.
3. Nomeie os métodos e ferramentas específicos que ele usaria.
4. Diga qual sinal externo (além de você ou do usuário) provaria objetivamente que o resultado está certo.

Em seguida, reescreva o prompt pedindo exatamente isso:
- Instrua o agente a **prototipar** qualquer decisão técnica que um experimento possa resolver (`../playbooks/prototype.md`) e recomendar uma opção com base no que observou.
- Deixe exclusivamente para o humano as escolhas de produto ou preferência que nenhum experimento consegue decidir.
