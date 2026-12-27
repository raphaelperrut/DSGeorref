# ADR-084 — Pasta de saída do lote, busca no mapa, apagar lote e instalação das IAs

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (D5 da SPRINT-009, 26/12/2026; formato da entrega, IAs, apagar e mapa da busca, 27/12/2026)
- **Bounded Contexts:** `BC-012` (entrega e instalação), `BC-010` (lote), `BC-003` e `BC-002` (projeto e permissão), `BC-016` (tela), `BC-005` e `BC-007` (comparação e limpeza)
- **Épico:** `EPIC-113` (#1334, SPRINT-009, lote 6)

## Contexto

Um lote terminava com a entrega espalhada: `cascata\entrega\final`, com cada foto em dois sistemas de referência, e cinco pacotes em `cascata\pacotes`. Nada dizia, junto, o que houve com as fotos que não deram, nem ligava a GeoTIFF à foto original. A busca do lugar não mostrava por onde passava. Não havia como apagar um lote, e quem instalava precisava já ter os modelos de IA.

## Decisão

- **D1, uma pasta de saída:** todo lote termina em `<pasta do lote>\entrega`, e só nela. Substitui os pacotes automáticos da ADR-078 D4; os zips continuam, só quando alguém pede.
  - `georreferenciadas/`: as GeoTIFFs **só em EPSG:4674**, com a máscara de cada uma.
  - `fotos.csv` e `fotos.json` (`lot-photos` 1.0.0): **toda foto do lote**, com o arquivo georreferenciado, a foto original de que saiu, o endereço das duas neste computador e a qualidade.
  - `sem-georreferencia/<foto>.json` (`lot-photo-undelivered` 1.0.0): o motivo, o lugar provável e cada imagem com que ela foi comparada, com o veredito do SGV.
  - `relatorios/`, `pontos/`, `fotos.geojson`, `LEIA-ME.txt`, `resultados.html` e `LICENCAS.txt`.
  - **É trocada inteira:** só quando a nova está completa. O que uma pessoa pôs nela continua lá, e uma pasta com esse nome que não foi feita pelo sistema não é tocada.
  - Uma cascata só com as fotos que faltavam (`-Entregue`) tem a sua em `<cascata>\saida`.
- **D2, a imagem em metros é de trabalho:** a comparação entre vizinhas usa a GeoTIFF em UTM enquanto o lote roda. No fim ela sai, mas só se a pasta de saída ficou pronta e se a foto tem a de EPSG:4674. Depois disso, a comparação lê a de 4674 na zona UTM dela, sem gravar nada. Em 9 pares reais de Piracanjuba, a diferença entre as fotos mudou no máximo 4 m, contra 15 a 45 m de desencontro.
- **D3, a busca no mapa:** antes de haver foto localizada, a página do lote mostra as folhas MI 1:100.000 e pinta de verde as já vistas, mais forte onde mais pontos concordaram. Ela lê o que a busca já grava; nada mudou no processamento. A folha com mais pontos aparece como "melhor até agora": o lugar só vale quando o verificador do mosaico confirma.
- **D4, apagar:** pede confirmação, e não tem volta na tela.
  - **Lote:** quem pode modificar o projeto, e só com o lote parado.
  - **Projeto:** só o dono, e leva os lotes junto. Com um deles rodando ou na fila, nada é apagado.
  - **Arquivos:** ficam no disco, a não ser que a pessoa marque a opção, que diz o tamanho. A pasta só sai se o pedido gravado nela é daquele lote, se nada nela está em uso e se não há fotos de lote nenhum dentro. **As fotos originais nunca saem.**
  - No banco, o registro fica marcado como apagado, com quem e quando; o tempo do lote continua servindo às estimativas.
- **D5, as IAs vêm sozinhas:** na instalação, a pasta de cada modelo pode ficar em branco. O DISK + LightGlue é baixado pronto; os pesos do LoFTR são baixados e convertidos num ambiente Python à parte, apagado no fim. Só fica o que tem o tamanho e o SHA-256 do manifesto em `infra/ai/model-packs`. Sem ONNX Runtime no `.venv`, entra o da placa NVIDIA, se houver, ou o do processador. **O mosaico Landsat e o modelo do terreno são de quem instala.** O produto continua sem importar PyTorch (ADR-074 D2).

## Limites

- Os endereços em `fotos.csv` e `fotos.json` são os do momento em que a pasta foi feita: se ela ou as fotos mudarem de lugar, valem os nomes.
- A conversão do LoFTR deu os mesmos bytes em Linux com Python 3.12 e 3.13. No Windows ainda não foi medida; se sair diferente, a instalação recusa e pede a pasta de outro computador.
- Entregas feitas antes desta decisão ficam como estão.
