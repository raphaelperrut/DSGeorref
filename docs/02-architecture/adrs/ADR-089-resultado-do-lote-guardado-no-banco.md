# ADR-089 — Resultado do lote guardado no banco

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (D1 a D6 em 31/12/2026)
- **Bounded Contexts:** `BC-010` (fila e telas dos lotes); `BC-012` (a pasta de saída)
- **Épico:** `EPIC-037` (#665); SPRINT-010
- **Requisitos:** `REQ-SCL-002` e `REQ-QUAL-002`

## Contexto

O banco guardava o pedido do lote e as decisões da revisão. O que o lote entregou só existia na pasta de saída: as telas a liam a cada visita, e um lote cuja pasta fosse movida ou apagada para liberar espaço perdia contagens, folhas, contorno e fotos.

## Decisão

- **D1, o que se guarda:** de cada lote, as contagens, as folhas, o contorno e as fotos sem lugar (`jobs.lot_results`); de cada foto, a situação, as medidas e o contorno (`jobs.lot_photos`). Nenhuma imagem.
- **D2, a pasta é a origem:** enquanto ela está lá, é ela que vale. Tamanho e data dos documentos dela, com o registro de formatos, formam uma impressão: quando muda, a cópia é refeita inteira. A cópia não é histórico: os ciclos de um lote são do EPIC-070.
- **D3, quando:** no fim do lote, quando a pasta acompanha uma revisão, quando o servidor liga (os lotes que já existiam) e quando alguém olha um lote cuja impressão mudou.
- **D4, sem a pasta:** o Histórico e a página do lote mostram a cópia e dizem que a pasta não está lá. Não há revisão, imagem nem arquivo para baixar, e nada é criado no lugar dela.
- **D5, o que não abre não substitui:** uma pasta de versão recusada (ADR-088) ou lida pela metade deixa a cópia como estava.
- **D6, apagar o lote** apaga a cópia.
- **D7, a pasta que mudou de lugar:** quem pode modificar o projeto informa onde ela está, só quando ela não está mais onde o sistema a deixou. Ela é aceita quando o `pacote.json` é daquele lote e todo arquivo da lista está lá com o mesmo SHA-256; arquivos a mais não impedem. Muda só o endereço no banco: nada na pasta é escrito. A revisão volta a funcionar, porque o `lote-exportar.ps1` procura no lugar novo o que o `completar.json` diz que está dentro da pasta. Apagar o lote com os arquivos não apaga uma pasta que a pessoa mudou de lugar.
- **D8, a procura é do banco:** um campo só, por folha MI ou INOM, nome de foto, de projeto ou de lote, ou data (a do fim do lote ou a da foto), em páginas de 50. O administrador acha o lote de um projeto privado pelo lugar e pelo nome, mas não pelas fotos, que ele não abre.
- **D9, a lista do acervo:** CSV (uma linha por foto) ou GeoPackage em EPSG:4674 (contornos dos lotes e das fotos), com a mesma procura da tela e só o que a pessoa pode ver. Sem imagens.
- **D10, a qualidade de cada foto:** o `sgv-verdict.json` já traz as medidas, os limites, os portões e o perfil com versão e SHA-256, e vai na pasta de saída em `relatorios`. O banco guarda só as medidas que as telas mostram; a prova é o arquivo.

## Limites

- Um lote cuja pasta sumiu antes desta versão não tem cópia: o Histórico diz só que a pasta não está lá.
- A conferência da pasta movida lê todos os arquivos da entrega: num lote de 10 GB leva alguns minutos.
- Um arquivo da entrega que a pessoa modificou impede informar a nova pasta: a mensagem diz qual é.
- Lotes feitos fora do servidor não entram.
