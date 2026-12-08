# Construir a Alavanca (`build-the-lever`)

**Quando aplicar:** Em qualquer trabalho não trivial — não apenas trabalho em massa: edições, migrações, análises ou checagens.

Quando o trabalho não for trivial, construa a ferramenta que executa ou prova o trabalho (codemod, script, gerador ou checagem reexecutável) em vez de fazer tudo manualmente. A régua é a não-trivialidade, não a repetição; pule a ferramenta apenas para duas ou três edições óbvias.

- Faça a primeira unidade manualmente; em seguida, construa a ferramenta e prove-a reexecutando sobre essa mesma unidade. Torne-a segura para reexecução.
- Uma ferramenta determinística vence paralelização manual (*fan-out*). Quando precisar paralelizar, escreva a receita, o contrato de verificação e os limites em um documento único que os workers leem e não podem alterar.
- Aplicar este princípio produz um arquivo. Nenhum script, codemod, gerador ou especificação no diff significa que você não o aplicou. Comite a ferramenta quando ela sobreviver à sessão.
- Construa o menor script que resolve ou prova a tarefa — nunca um framework.
