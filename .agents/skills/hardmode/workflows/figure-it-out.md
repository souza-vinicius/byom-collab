# Figure It Out

**Quando aplicar:** Quando a tarefa é grande, transversal, não supervisionada ou não se encaixa em nenhum playbook pronto. O primeiro entregável antes de escrever código é o próprio fluxo de trabalho: uma sequência de fases que escala o rigor ao risco, usa método científico e deixa trilha auditável.

## Início

Abra o checklist com o primeiro item sendo revisar a seção **Princípios** de `../SKILL.md`, seguido das fases abaixo.

## Fase A: Frame

Ancore na realidade antes de se comprometer. Não inicie a execução até conseguir declarar:
- A definição de pronto como um **predicado falsificável** (`../principles/prove-it-works.md`).
- O escopo quantificado: unidades aproximadas, esforço e bloqueios descobertos na exploração inicial.
- O nível de rigor (com viés alto): portas de mão única e alto raio de impacto recebem mais gates; passos reversíveis e baratos recebem menos. Rigor significa gates e artefatos, não "tentar com mais força".

Em trabalho reversível, prossiga sem bloquear (`../principles/never-block-on-the-human.md`); em runs de várias horas, apresente o enquadramento e tradeoffs em um único checkpoint antes de disparar.

## Fase B: Desenhar o workflow

Decomponha em unidades atômicas e integráveis de forma independente. Ordene pelos maiores desconhecidos primeiro. Infraestrutura e verificação vêm antes de features (`../principles/foundational-thinking.md`).

- Construa o harness de verificação antes da mudança, capturando a baseline do estado anterior para que a checagem leia *"valor antigo vs. valor novo"*.
- Para decisões arquiteturais de mão única, rode `architect.md` (que escala para `arena.md` se necessário). Pule em trabalho mecânico cujo formato já está definido (`../principles/laziness-protocol.md`).
- Defina o que paraleliza apenas em costuras limpas, com worktree/branch isolado por worker (`../principles/separate-before-serializing-shared-state.md`).
- Escreva a lista desenhada de fases e adicione seus passos concretos ao checklist entre a Fase C e a Fase D.

## Fase C: Executar o loop científico

Cada unidade é um experimento: declare a hipótese, faça a menor mudança, meça contra o predicado no artefato real, mantenha se avançou ou reverta se falhou (`../principles/sequence-verifiable-units.md`).

- Verifique inspecionando o artefato real, nunca autorrelato. Quando algo passar fácil demais, desconfie do método de observação antes do sistema.
- Emparelhe trabalho delegado com verificação independente. Se o gate estiver falho, corrija o gate em mudança própria em vez de contorná-lo.
- Vereditos válidos são apenas `VERIFIED`, `NOT VERIFIED` ou `INCONCLUSIVE`. `INCONCLUSIVE` não é aprovação. Nunca esconda um resultado negativo.

## Fase D: Manter trilha de auditoria

Registre cada marco relevante usando `decision-log.md` ao longo da execução (uma linha por unidade concluída ou pivô, nunca tudo no final). Em trabalho ambicioso, comite o TSV no PR para que o revisor possa auditar a jornada.

## Fase E: Verificar e entregar

Valide o todo contra o predicado da Fase A no produto real (não só no harness). Codifique qualquer correção recorrente como lint, tipo, teste ou script (`../principles/encode-lessons-in-structure.md`).

**Resposta final:** playbook desenhado, nível de rigor e justificativa, caminho do log de decisões, o que foi verificado contra o predicado e o que permanece em aberto.
