# ADR-091 — Lote feito fora do servidor

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (D1 a D4 em 31/12/2026)
- **Bounded Contexts:** `BC-010` (fila e telas dos lotes); `BC-012` (a pasta de saída); `BC-016` (o comando)

## Contexto

Lotes feitos pelos roteiros de `infra/lots`, antes do servidor ou sem ele, não aparecem nas telas. O primeiro é o do AST10-CG, com 103 fotos prontas. Os arquivos necessários já existem; faltam a pasta de saída, que os roteiros antigos não faziam, e o registro no banco.

## Decisão

- **D1, a pasta de saída:** é feita por `lote-exportar.ps1`, o mesmo de todo lote, dentro da pasta do lote. Cada GeoTIFF é outro nome do arquivo que já existe. Nada é processado e nenhum arquivo existente muda. Além dela, o comando grava `pedido.json`, com `Importado`, e o `completar.json` da cascata que fez a entrega, se ele não existir.
- **D2, um comando:** `ops server-import` (`infra/server/importar-lote.ps1`), no computador do servidor, ligado ou não. Confere tudo antes de gravar: o projeto existe na tela, as fotografias estão na pasta informada, e a pasta ou o nome ainda não são de outro lote. O lote só entra no banco depois de a pasta de saída estar pronta.
- **D3, um lote como os outros:** mapa, resultado, revisão, histórico, origem e pacote de reprodução. Entra pronto, com a data do último GeoTIFF. Não mostra etapas nem duração, que ninguém registrou, e não entra na conta do tempo dos próximos lotes.
- **D4, apagar:** apagar o lote na tela tira só o registro. A pasta não foi feita pelo servidor, e ele nunca a apaga; a tela nem oferece.

## Limites

- Numa pasta com mais de uma cascata, vale a informada em `-Cascata`; as outras servem para achar os registros.
- O projeto da câmera é procurado em `projetos` pela câmera e pelo terreno que as fotos usaram. Sem ele, o pacote de reprodução não sai; o resto funciona.
