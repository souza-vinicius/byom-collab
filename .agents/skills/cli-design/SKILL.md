---
name: cli-design
description: "Desenha CLI previsível e composável: gramática, flags, ajuda, erros, códigos de saída e modo --json."
version: 1.0.0
author: Vinicius Costa
license: MIT
metadata:
  tags: "cli, command-line, ux, exit-codes, json-output"
  related_skills: "hardmode, software-design, frontend-design"
---

# CLI Design

Uma CLI é uma API com teclado. Quem chama é um humano apressado ou um script sem olhos. As duas audiências exigem o mesmo contrato: gramática estável, saída parseável, falha explicada e código de saída confiável. A implementação e a verificação de engenharia ficam com a skill `hardmode`; aqui o escopo é a superfície de linha de comando.

## Quando usar

- Criar um comando novo, script com flags ou binário distribuído.
- Adicionar subcomando, flag ou modo de saída a uma CLI existente.
- Revisar ajuda, erros ou códigos de saída de ferramenta já publicada.
- Automatizar uma CLI em CI, script ou agente, onde parsing e exit code importam.
- Unificar comandos de um projeto que cresceu sem gramática definida.

Não use para decisão de arquitetura interna do programa. Para isso, `hardmode` com o playbook `feature` ou `refactoring`.

## Regras duras

1. **Uma gramática só.** Escolha noun-verb (`app deploy`) ou verb-noun (`deploy app`) e mantenha em todos os comandos. Misturar as formas quebra memória muscular e script.
2. **Sem argumento mostra ajuda e sai 0.** Comando desconhecido ou incompleto explica o que faltou e sai diferente de 0. Ajuda nunca é erro.
3. **Flag opcional não vira posicional.** `tool build --force` não aceita `tool build force`. Posicional é dado obrigatório; flag é opção nomeada.
4. **stdout é dado, stderr é diagnóstico.** Progresso, aviso e erro vão para stderr. O stdout de `--json` é um objeto único e parseável, sem log misturado.
5. **Exit code documentado e estável.** 0 sucesso, 1 erro genérico, 2 uso inválido, mais códigos de domínio. Script depende disso; mudar código é breaking change.
6. **Sem TTY, sem prompt.** Se `stdin` ou `stdout` não é terminal, nunca bloqueie esperando confirmação. Exija `--yes` para automação e falhe com instrução clara quando faltar.
7. **Default seguro.** Nada destrutivo roda sem confirmação ou flag explícita. O default é o caminho reversível.
8. **Erro acionável.** Diga o que aconteceu, o que fazer e o comando exato para corrigir. Sem stack trace por padrão; `--debug` libera o detalhe.

## Procedimento

1. Escreva a sinopse em uma frase: `<tool> <verbo> <objeto> [flags]`.
2. Liste os comandos e escolha a gramática. Registre a escolha no topo do spec.
3. Para cada comando, defina posicionais, flags, tipos e defaults. Só aceite o que o comando usa.
4. Atribua códigos de saída por caso, incluindo os de domínio.
5. Defina o schema JSON de saída com campos e tipos estáveis.
6. Gere a ajuda a partir do mesmo schema que valida as flags.
7. Implemente validação na fronteira: tipo, faixa e combinação de flags.
8. Preencha `templates/command-spec.md` antes de codar cada comando.
9. Teste help, erro de uso, `--json` e código de saída na superfície real.
10. Versione a CLI e registre mudança incompatível em changelog.

## Gramática de comandos

Escolha uma forma e mantenha. Noun-verb escala quando o domínio tem muitos recursos (`user create`, `repo list`, `app logs`). Verb-noun é mais direto para ferramenta pequena com poucos objetos (`deploy`, `rollback`, `status`).

Regras que valem nas duas:

- Subcomando inexistente sugere o mais próximo: `tool deply` responde `did you mean 'deploy'?` e sai 2.
- Grupo sem subcomando lista os subcomandos disponíveis e sai 0.
- Flags globais (`--json`, `--verbose`, `--yes`) valem antes ou depois do subcomando, sempre igual.
- Um comando faz uma coisa. `app deploy --restart --migrate` vira três comandos ou um `--with` explícito.

```
app deploy --env prod --tag v1.2.0
app status --json
app logs --follow
```

## Flags e defaults

- Nome longo sempre; curto só para uso frequente (`-v`, `-f`, `-n`).
- Booleanas afirmativas: `--follow`, `--force`. Evite `--no-x` como única forma; aceite quando o default for ligado.
- Valores com unidade explícita: `--timeout 30s`, `--interval 500ms`.
- Default documentado na ajuda e coberto por teste. `--timeout 0` desabilita, se isso fizer sentido.
- Variável de ambiente como fallback, nunca como substituto silencioso. Precedência flag > env > config > default, e `--help` declara isso.
- Repetir a flag não duplica efeito. Idempotência segue `hardmode`, princípio `make-operations-idempotent`.

## Ajuda

A ajuda é a documentação principal. Sai do mesmo schema que valida as flags, para não divergir.

`tool --help` cobre sinopse, descrição em uma frase, comandos, flags globais e um exemplo real.
`tool cmd --help` cobre sinopse, argumentos, flags com tipo e default, códigos de saída do comando e dois exemplos, um simples e um com `--json`.

- Exemplo precisa rodar como está. Copiar e colar deve funcionar.
- Ordem fixa: sinopse, descrição, uso, argumentos, flags, exemplos, códigos.
- Nada de ajuda escrita à mão em paralelo ao parser. Duas fontes divergem; use uma.
- `tool help cmd` e `tool cmd --help` produzem a mesma saída.

## Erros e códigos de saída

Erro vai para stderr: uma linha de resumo e, quando útil, uma linha de correção.

```
erro: flag desconhecida --jsn
dica: você quis dizer --json?
uso: app status [--json]
```

| Código | Significado |
| :--- | :--- |
| 0 | Sucesso, incluindo `--help` |
| 1 | Erro genérico de execução |
| 2 | Uso inválido: argumento, flag ou combinação |
| 3+ | Códigos de domínio, documentados na ajuda do comando |

- Uso inválido sai 2, ou 64 no padrão sysexits se o projeto já usa. Escolha um e mantenha.
- Falha de rede, permissão ou estado externo usa código de domínio quando o script precisa distinguir.
- Nunca retorne 0 com erro escrito na saída. Exit code mentiroso quebra CI.
- Stack trace só com `--debug`. O erro padrão é para o operador, não para o autor da ferramenta.

## Saída para humano e para máquina

- Modo humano é o default: texto alinhado, cabeçalho curto, cor só quando `stdout` é TTY e `NO_COLOR` não está setado.
- `--json` emite um objeto único com envelope estável: `{"ok": true, "data": {...}}` ou `{"ok": false, "error": {...}}`. Sem array solto e sem NDJSON, a menos que exista `--ndjson` própria.
- Campo JSON é contrato: nome, tipo e semântica estáveis. Adicionar campo é compatível; renomear ou remover não é.
- Progresso e log vão para stderr mesmo em `--json`, então `tool --json | jq` funciona.
- Nada de tabela colorida, spinner ou barra de progresso dentro do JSON.

## Operações destrutivas

- Ação irreversível pede confirmação interativa quando há TTY.
- Sem TTY ou com `--yes`, executa sem prompt. Sem `--yes` e sem TTY, falha com `rode com --yes para confirmar em modo não interativo`.
- `--dry-run` mostra o plano, sai 0 e não altera nada. É o default recomendado para operação em lote.
- Operação idempotente quando possível: repetir `create` ou `apply` converge para o mesmo estado, sem duplicar recurso.
- O alvo aparece na confirmação e no resultado: `Deletar 3 branches: a, b, c?`

## Verificação

Rode na superfície real antes de declarar pronto:

```
tool --help; echo $?                    # 0
tool cmd --help | head -20              # exemplo visível
tool comando-inexistente; echo $?       # 2
tool cmd --flag-invalida; echo $?       # 2
tool status --json | jq .ok             # true
tool status --json 2>/dev/null | jq .   # stderr não polui
printf '' | tool delete x; echo $?      # sem TTY e sem --yes: falha
```

Confirme: ajuda sai 0, uso inválido sai 2, `--json` parseia, stdout e stderr separados, prompt não trava sem TTY. O gate de prova segue `hardmode`, princípio `prove-it-works`. Checklist completo em `references/cli-checklist.md`.

## Arquivos

- `templates/command-spec.md`: spec de um comando, para preencher antes de codar.
- `references/cli-checklist.md`: itens verificáveis de revisão da superfície de CLI.
