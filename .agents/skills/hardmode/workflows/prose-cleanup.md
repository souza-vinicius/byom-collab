# Prose Cleanup (Limpeza de Escrita e Remoção de Tiques de IA)

**Quando aplicar:** Em qualquer prosa produzida para humanos — respostas no chat, documentação, descrições de PR, mensagens de commit e entradas de log de decisão.

Edite o texto para remover padrões artificiais de IA preservando o sentido exato e o tom técnico adequado.

## Catálogo de regras

1. **Sem gerúndios de enfeite no fim da frase** que não adicionam fato novo (*"destacando..."*, *"garantindo assim..."*, *"promovendo..."*).
2. **Sem atribuições vagas** (*"especialistas acreditam"*, *"boas práticas dizem"*). Cite a fonte concreta ou delete.
3. **Sem vocabulário inflado de IA:** evite *adicionalmente*, *crucial*, *mergulhar fundo*, *aprimorar*, *fomentar*, *cenário/panorama*, *fundamental/crucial/pivotal*, *demonstrar/evidenciar*, *testemunho*, *robusto*, *vibrante*, *alavancar*.
4. **Prefira "é" ou "tem"** em vez de *"serve como"*, *"atua como"*, *"possui como diferencial"*.
5. **Sem "não apenas X, mas também Y".** Afirme o ponto diretamente.
6. **Não force listas em trios** apenas por simetria retórica.
7. **Um nome por conceito.** Repita o termo real em vez de inventar sinônimos elegantes.
8. **Sem "de X a Y"** salvo quando X e Y estiverem em uma escala real.
9. **Evite excesso de travessões e parênteses encadeados.** Prefira ponto final ou vírgula clara.
10. **Dois-pontos vão antes de lista ou exemplo**, não como muleta conectiva no meio de frases comuns.
11. **Não coloque negrito em todo substantivo ou sigla.** Use negrito com parcimônia.
12. **Sem rótulo em negrito que repete a própria frase** (ex.: `**Performance:** A performance melhorou...`).
13. **Títulos em estilo frase (*sentence case*).**
14. **Sem emojis decorativos** em texto técnico.
15. **Sem frases de chatbot** (*"Espero que isso ajude!"*, *"Qualquer dúvida, estou à disposição!"*).
16. **Sem aberturas bajuladoras** (*"Ótima pergunta!"*, *"Excelente ponto!"*). Responda diretamente.
17. **Corte enchimento:** *"a fim de"* vira *"para"*; delete *"é importante notar que"*, *"vale ressaltar que"*.
18. **No máximo um atenuador (*hedge*):** *"pode"*. Corte pilhas de *"potencialmente pode talvez"*.
19. **Sem conclusões genéricas.** Feche com fatos concretos ou próximos passos objetivos.
20. **Sem metáforas abstratas vazias** (*substrato*, *alavanca estratégica*, *paradigma*, *estrela guia*, *volante*). Use a palavra concreta do domínio.
21. **Diga o que faz, não como "parece".** Nomeie o mecanismo ou o número; corte qualquer frase que poderia ser colada intacta na documentação de outro projeto.
22. **Uma ideia por frase.** Divida qualquer frase que exija releitura.
23. **Voz ativa.** Nomeie o ator salvo quando for desconhecido ou irrelevante.
24. **Corte advérbios fracos** ou use um verbo mais forte; dê o número real.
25. **Use a palavra simples:** *"usar"* em vez de *"utilizar"*.
26. **Frases completas** com artigos e verbos, sem metáforas personificando código.
