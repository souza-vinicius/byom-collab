# Provar que Funciona (`prove-it-works`)

**Quando aplicar:** Após concluir qualquer tarefa, antes de declará-la pronta.

Verifique toda entrega checando o artefato real diretamente: execute a feature, leia o valor real produzido, inspecione o diff. Proxies (horário de modificação de arquivo, autorrelato, saída em cache ou "compila") não contam. Quando uma checagem falhar, desconfie primeiro do método de observação antes de assumir que o sistema está quebrado ou correto.

- Sempre que possível, transforme a checagem em script. Um script determinístico que reexecuta a comparação supera uma inspeção manual pontual.
- Mantenha a saída da prova visível para o humano e comite o script apenas quando a trilha precisar permanecer auditável no futuro.
