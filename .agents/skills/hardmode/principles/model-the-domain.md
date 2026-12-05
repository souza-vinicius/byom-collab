# Modelar o Domínio (`model-the-domain`)

**Quando aplicar:** Ao escrever lógica com estado, código com muitas ramificações ou suposições de formato repetidas em vários arquivos.

Codifique o domínio em uma estrutura de dados em vez de espalhá-lo em condicionais. A estrutura certa torna estados inválidos irrepresentáveis e elimina ramos `if/else`.

- Prefira uma máquina de estados a booleanos espalhados ou checagens de fase.
- Prefira um modelo tipado a parâmetros soltos.
- Prefira um mapa, registro ou união discriminada a ramificações repetidas entre arquivos.
- Prefira um reducer a mutações ad-hoc, e um índice, fila ou coleção normalizada quando o padrão de acesso pedir.

Não force abstração: mantenha código simples quando o formato for claro, local e improvável de crescer. Desconfie de qualquer abstração que adicione indireção sem remover ramos ou estados inválidos.

**Sinal de alerta:** uma feature que exige adicionar mais um ramo em uma cadeia de `if/else`, ou criar um segundo booleano que precisa ficar sincronizado com o primeiro.
