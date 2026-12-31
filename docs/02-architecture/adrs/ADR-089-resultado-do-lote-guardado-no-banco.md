# ADR-089 — Resultado do lote guardado no banco

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (D1 a D6 em 31/12/2026)
- **Bounded Contexts:** `BC-010` (fila e telas dos lotes); `BC-012` (a pasta de saída)
- **Épico:** `EPIC-037` (#665); SPRINT-010
- **Requisitos:** `REQ-SCL-002` e `REQ-QUAL-002` (lote 2)

## Contexto

O banco guardava o pedido do lote e as decisões da revisão. O que o lote entregou só existia na pasta de saída: as telas a liam a cada visita, e um lote cuja pasta fosse movida ou apagada para liberar espaço perdia contagens, folhas, contorno e fotos.

## Decisão

- **D1, o que se guarda:** de cada lote, as contagens, as folhas, o contorno e as fotos sem lugar (`jobs.lot_results`); de cada foto, a situação, as medidas e o contorno (`jobs.lot_photos`). Nenhuma imagem.
- **D2, a pasta é a origem:** enquanto ela está lá, é ela que vale. Tamanho e data dos documentos dela, com o registro de formatos, formam uma impressão: quando muda, a cópia é refeita inteira. A cópia não é histórico: os ciclos de um lote são do EPIC-070.
- **D3, quando:** no fim do lote, quando a pasta acompanha uma revisão, quando o servidor liga (os lotes que já existiam) e quando alguém olha um lote cuja impressão mudou.
- **D4, sem a pasta:** o Histórico e a página do lote mostram a cópia e dizem que a pasta não está lá. Não há revisão, imagem nem arquivo para baixar, e nada é criado no lugar dela.
- **D5, o que não abre não substitui:** uma pasta de versão recusada (ADR-088) ou lida pela metade deixa a cópia como estava.
- **D6, apagar o lote** apaga a cópia.

## Limites

- Um lote cuja pasta sumiu antes desta versão não tem cópia: o Histórico diz só que a pasta não está lá.
- Informar a nova pasta, procurar por foto e baixar a lista do acervo são o lote 2 do épico.
- Lotes feitos fora do servidor não entram.
