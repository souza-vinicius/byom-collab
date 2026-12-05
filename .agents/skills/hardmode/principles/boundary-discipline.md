# Disciplina de Fronteiras (`boundary-discipline`)

**Quando aplicar:** Ao implementar validação, tratamento de erros ou adaptadores de framework.

Valide, estreite tipos e trate erros onde os dados cruzam uma fronteira do sistema (argumentos de CLI, arquivos de configuração, APIs externas, rede). Por dentro, confie nos tipos: sem revalidação e sem checagens redundantes de `null`/`nil`.

- Faça parse dos dados brutos para tipos de domínio na fronteira e mantenha tipos de transporte ou framework fora da superfície pública.
- A lógica de negócio vive em funções puras sem dependência de framework. A casca (*shell*) que as chama deve ser fina.

**Dois testes:**
1. Este dado está cruzando uma fronteira agora? Se não, a validação é redundante.
2. Isto pode ser uma função pura que a casca apenas chama? Se sim, extraia.
