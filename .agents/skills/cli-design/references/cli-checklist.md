# Checklist de CLI

Marque cada item com evidência (comando rodado ou linha do código). Item sem prova é `NÃO VERIFICADO`, não `PASS`.

## Gramática e nomes

1. Uma única gramática (noun-verb ou verb-noun) em todos os comandos.
2. Subcomando desconhecido sugere o mais próximo e sai diferente de 0.
3. Grupo sem subcomando lista os filhos e sai 0.
4. Flag global funciona antes e depois do subcomando, com o mesmo efeito.

## Argumentos e flags

5. Nenhuma flag opcional aceita ser passada como posicional.
6. Toda flag tem tipo, default e descrição na ajuda.
7. Flag que o comando não usa não existe.
8. Combinação inválida de flags falha com mensagem de uso e sai 2.
9. Variável de ambiente tem precedência declarada: flag > env > config > default.

## Ajuda

10. `tool --help` sai 0 e mostra sinopse, comandos, flags globais e exemplo.
11. `tool cmd --help` sai 0 e mostra argumentos, flags com default, exemplos e códigos.
12. Todo exemplo da ajuda roda como está, copiado e colado.
13. Ajuda vem do mesmo schema do parser, sem texto duplicado à mão.

## Saída

14. stdout contém apenas dado; progresso, aviso e erro vão para stderr.
15. `tool cmd --json | jq .` parseia sem ruído de log.
16. `--json` emite um objeto único com envelope `ok` e `data` ou `error`.
17. Cor e spinner só aparecem com TTY e sem `NO_COLOR`.

## Erros e códigos

18. Exit code 0 para sucesso e para `--help`.
19. Exit code 2 para uso inválido, estável entre versões.
20. Mensagem de erro diz o que aconteceu, o que fazer e o comando de correção.
21. Nenhum caminho retorna 0 com erro impresso na saída.
22. Stack trace só aparece com `--debug`.

## Destrutivo e automação

23. Sem TTY e sem `--yes`, operação destrutiva falha com instrução, sem travar em prompt.
24. Repetir o comando com o mesmo alvo não duplica efeito, e `--dry-run` não altera estado.

## Fechamento

Rode a sequência de verificação de `SKILL.md`, seção Verificação, e anexe a saída real. Depois disso, a superfície está provada; antes, não.
