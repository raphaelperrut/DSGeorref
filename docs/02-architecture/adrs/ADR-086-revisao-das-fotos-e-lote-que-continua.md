# ADR-086 — Revisão das fotos do lote e lote que continua de onde parou

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (tela em 26/12/2026; correções do mapa, passo real e continuação em 27/12/2026)
- **Bounded Contexts:** `BC-010` (lote, e as decisões da revisão guardadas junto dele), `BC-011` (regra da revisão), `BC-012` (entrega), `BC-007` (veredito e etiqueta), `BC-002` (permissão), `BC-016` (telas)
- **Épicos:** `EPIC-035` (#602) e `EPIC-064` (#605); SPRINT-009 (#1334), lote 8
- **Requisitos:** `REQ-EPIC-035` e `REQ-REV-004`

## Contexto

O SGV aceita, rejeita ou deixa uma foto para uma pessoa olhar. Essa terceira resposta não tinha tela: a foto saía junto das prontas, e olhar era abrir a GeoTIFF num programa à parte.

No primeiro lote rodado no Windows do Owner, o servidor foi desligado no meio do casamento. O lote voltou sozinho, mas o casamento recomeçou do zero e perdeu uns 55 minutos. A tela não dizia isso: mostrava uma porcentagem que não correspondia ao que estava sendo feito, e a barra voltava quase ao começo.

## Decisão

### Revisão

- **D1, quem pode ser revisada:** só a foto com veredito `reviewable` e com todos os hard gates passados. Aceita, rejeitada ou com um hard gate reprovado não tem decisão, por ninguém. O veredito do SGV não muda com a revisão.
- **D2, uma foto por vez:** cada pedido decide uma foto. Não há aprovação em grupo.
- **D3, a fila se explica:** vem primeiro a foto mais perto de ser rejeitada, pela medida que mais se afastou do que o SGV aceita (0) na direção do que ele rejeita (1). O desencontro com as vizinhas também conta. Cada foto mostra os motivos em palavras. O filtro por situação fica no Resultado.
- **D4, toda decisão fica guardada** (`jobs.lot_reviews`, esquema `jobs_v20`): quem, quando, qual e o SHA-256 do veredito. Nenhuma é alterada ou apagada; mudar de ideia é outra decisão, e vale a última. Quem decide sem ter visto a decisão de outra pessoa é avisado, e a dela fica.
- **D5, quem decide:** quem pode modificar o projeto (`lot:review`). Quem só visualiza vê o resultado.
- **D6, a tela:** a foto sobre a imagem de satélite do mesmo lugar, com um controle que vai de uma à outra, e dois botões. A imagem é feita só da área da foto, na nitidez que as cenas têm.
- **D7, a pasta de saída acompanha:** o servidor grava `revisao.json` na pasta do lote e refaz a `entrega` com o mesmo roteiro que a fez. A recusada vai para `recusadas/` e sai do contorno e da etiqueta; `fotos.json`, `fotos.csv` e o LEIA-ME dizem o que foi decidido. **Nenhum arquivo é apagado**, a cascata não muda, e aprovar de novo traz a foto de volta. A pasta nova só toma o lugar da outra quando está inteira. Enquanto isso, a tela avisa; se não der, por um arquivo aberto, o servidor tenta outra vez.
- **D8, quem se apoiou numa recusada:** a foto posicionada pelas vizinhas, e que encosta numa recusada, continua entregue, com o aviso para conferir. O sistema não a recusa sozinho.

### Lote que continua

- **D9:** cada passo da cascata deixa uma marca com a entrada e a saída dele. Ao religar, o passo com a mesma entrada é aproveitado; o que ficou pela metade é refeito inteiro. Um teste compara, arquivo a arquivo, uma cascata interrompida com outra que não foi: o resultado é o mesmo.
- **D10, o passo real:** a etapa do casamento mostra a rodada, a fonte das imagens, o que está fazendo e quantas fotos ("Rodada 1, Landsat: gravando os arquivos, 5 de 8"), e avisa quando o lote seguiu de onde parou. A barra soma o tempo das etapas e não conta o tempo com o servidor desligado.
- **D11, o mapa:** o quadro da área das imagens de satélite só aparece durante a etapa que as baixa.

## Limites

- A vizinhança da D8 é por área em comum, não pelos pontos que foram de fato usados: pode avisar a mais.
- Lotes feitos antes desta decisão podem ser revisados se a cascata ainda estiver na pasta do lote.
- A revisão não corrige pontos nem refaz o ajuste: isso é do EPIC-062, adiado pelo Owner.
