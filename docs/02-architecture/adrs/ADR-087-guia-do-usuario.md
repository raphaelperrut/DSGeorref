# ADR-087 — Guia do usuário dentro do sistema

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (o guia como último lote da sprint em 26/12/2026; início em 27/12/2026)
- **Bounded Contexts:** `BC-016` (guia e telas)
- **Épico:** `EPIC-036` (#603); SPRINT-009, lote 9
- **Requisitos:** `REQ-UX-003` e `REQ-AI-016`

## Contexto

As telas dizem o que está acontecendo, mas não ensinam: quantas fotos pôr num lote, como saber a resolução, o que olhar numa revisão, o que fazer quando uma foto não dá. Isso estava só nas conversas e nos documentos do repositório.

## Decisão

- **D1, onde fica:** no próprio sistema, em `Guia`, no topo. Cada assunto tem um endereço (`/guia/revisao`), e funciona sem internet. O texto existe nas duas línguas da instalação.
- **D2, a ajuda aparece onde a dúvida surge:** a resolução, o lote parado, a foto que não deu, a revisão e a IA têm um link para o assunto. Ele abre em outra aba, para não perder o que está na tela.
- **D3, os motivos não se separam das telas:** o guia mostra a mesma frase que a tela mostra. Um motivo novo sem o que fazer no guia não compila.
- **D4, exemplos desenhados:** as ilustrações são desenhos feitos pela página, de um lugar que não existe. Nenhuma foto real, do AST-10 ou de satélite, entra no guia, então não há licença de terceiro.
- **D5, o lote de exemplo é um exercício:** quatro fotos desenhadas, com os mesmos controles da revisão. Cada resposta é explicada. Ele não cria projeto nem lote, e nada vai para o servidor.
- **D6, a IA:** o guia diz o que ela faz, quando é usada, quanto custa e o que faz mal, com o nome e a versão de cada pacote do registro. O cartão da foto diz qual IA a casou. Não há modo de IA para escolher.

## Limites

- O exemplo não mostra o processamento: a busca e o casamento só se veem num lote real.
- Os tempos citados são os medidos até 27/12/2026, em uma placa RTX 4060 e em um processador.
- O guia não guarda o que cada pessoa já leu.
