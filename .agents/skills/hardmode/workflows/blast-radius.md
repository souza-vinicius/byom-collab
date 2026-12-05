# Blast Radius (Raio de Impacto)

**Quando aplicar:** Antes de entregar uma mudança aparentemente pequena mas arriscada, ou ao revisar um diff em que você ainda não confia.

Complementa `how.md` (o que o código faz) e `why.md` (por que foi desenhado assim): o `blast-radius` descobre **o que a mudança pode quebrar em outro lugar**, além do que um `grep` de chamadores mostra.

## Não confie na sua própria explicação

Um relatório de impacto que "soa convincente" não vale nada sem prova. Encontre o **único fato central** do qual a segurança da mudança depende e prove-o executando código real.

### Escala de certeza (vá o mais fundo que for barato e diga onde parou)
1. **Você afirmou.** Sem valor sozinho.
2. **Você apontou a linha.** Um `arquivo:linha` real ou o código-fonte da biblioteca usada.
3. **Você demonstrou impossibilidade.** Percorreu o caminho de falha passo a passo mostrando que não é alcançável.
4. **Você executou.** Um script ou teste chamando o código real que falha ruidosamente se você estiver errado.
5. **Você reproduziu na aplicação em execução.**

O nível 4 geralmente exige apenas um pequeno script que importa a mesma biblioteca do projeto e chama a função sob suspeita.

## Passos

1. **Leia a mudança completa:** diff, símbolos adicionados/alterados/removidos e efeitos implícitos que o diff não explicita (incluindo commits do PR).
2. **Encontre o fato central de segurança:** a maioria das mudanças arriscadas é segura por causa de um único fato (ex.: *"esta chamada só remove entradas já expiradas do cache e nada mais"*). Concentre esforço em provar ou refutar esse fato em vez de listar dezenas de hipóteses vagas.
3. **Olhe onde o `grep` para:** leia o código-fonte da biblioteca chamada na versão pinada (e patches locais), verifique ordem de execução (microtasks, teardown/unmount, concorrência) e contratos implícitos (JSON de API, coluna de banco, formato binário/wire, outro serviço lendo os mesmos dados, feature flags, consumidores a 2–3 saltos de distância).
4. **Seja honesto sobre cada risco:** estime probabilidade real e custo real se quebrar. Separe **riscos confirmados** de **itens checados e descartados**. Cite sempre `arquivo:linha` real (uma busca sem resultados também é evidência; nunca invente chamadores).
5. **Prove o fato central:** escreva e execute o script/teste contra o código real e cole a saída observada.
6. **Mudança grande ou ampla:** rode como `arena.md` para obter perspectivas independentes e mesclar achados reais.

## Saída esperada

Aplique `prose-cleanup.md` ao texto final e remova dados privados se for publicar externamente:
- **O que muda:** incluindo efeitos não óbvios.
- **O fato central de segurança:** enuncie o fato, o nível alcançado (1–5) e a prova executada (ou marque explicitamente como **não provado**).
- **Riscos confirmados:** como quebra, `arquivo:linha`, probabilidade/impacto, como verificar e prova executada.
- **Descartados:** o que foi checado e por que está seguro.
- **Antes de fazer merge:** o teste ou script mais barato que pegaria o bug real.
