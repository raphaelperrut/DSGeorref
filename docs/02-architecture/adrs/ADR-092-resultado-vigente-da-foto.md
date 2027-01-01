# ADR-092 — Resultado vigente da mesma foto em vários lotes

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (D1 a D6 em 01/01/2027)
- **Requisito:** `REQ-EPIC-070`
- **Bounded Contexts:** `BC-012` (o resultado); `BC-010` (lotes, banco e telas)
- **Profile:** `infra/result-profiles/resultado-vigente-0.1.0.json`

## Contexto

A mesma fotografia pode estar em mais de um lote: por engano, ou porque a pessoa quis tentar de novo. Cada lote tem a sua pasta, e nada ligava um resultado ao outro. O lote mais novo não é sempre o melhor: nas 14 fotos de Piracanjuba rodadas duas vezes, uma melhorou 8 m e cinco pioraram de 0,7 a 2,4 m.

## Decisão

- **D1, a mesma foto:** a do mesmo SHA-256 da fotografia (`jobs.lot_origins`), dentro do mesmo projeto. O nome não conta. Só entram resultados com GeoTIFF.
- **D2, o que vale:** primeiro a aceita pelo verificador, depois a aprovada por uma pessoa, depois a que falta revisar. A recusada nunca vale. Na mesma situação, a de menor erro estimado; com diferença de até 1 m, a mais recente. O resultado cuja pasta não está lá só vale quando não há outro. O 1 m é provisório.
- **D3, a pessoa decide:** quem pode revisar o lote pode escolher outro resultado, ou voltar à regra. A escolha continua valendo quando aparece um lote novo. Se o escolhido for recusado, ou o lote dele for apagado, volta a regra.
- **D4, o histórico:** `jobs.photo_results` guarda cada resultado de cada foto como saiu, com o SHA-256 da GeoTIFF e as medidas; `jobs.photo_choices`, as escolhas; `jobs.lot_reviews`, as decisões da revisão. O banco recusa mudar uma linha. Os resultados saem quando a pessoa apaga o lote. Nenhuma imagem é guardada.
- **D5, as telas e o que se baixa:** a foto diz quando o resultado que vale está em outro lote. "Ver detalhes" mostra todos, lado a lado, com o erro, a imagem usada, a distância até o que vale, o motivo e o histórico. No Histórico a pessoa marca os lotes e baixa de uma vez:
  - **uma de cada foto, a melhor**, pela mesma regra, só entre os lotes marcados, mesmo de projetos diferentes. Vão a GeoTIFF, a máscara, os relatórios e os pontos de cada uma, as licenças dos lotes e um `fotos.csv` que diz de que lote cada foto veio;
  - **todas, separadas por lote**, cada lote inteiro na pasta dele.
- **D6, o processamento não muda.** Vigente é uma marca: nenhum arquivo é movido, mudado ou apagado por causa dela. A correção feita por uma pessoa (EPIC-062) será mais um resultado.

## Limites

- Uma foto de um lote sem o registro de proveniência do GeoTIFF não é reconhecida em outro.
- O histórico de um lote anterior a esta versão começa no que a pasta dele tem hoje.
- A marca de vigente é de um projeto só. Lotes de projetos diferentes só são comparados quando a pessoa os marca juntos para baixar.
