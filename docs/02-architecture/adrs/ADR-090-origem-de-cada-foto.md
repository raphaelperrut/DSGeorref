# ADR-090 — Origem de cada foto entregue

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (D1 a D6 em 31/12/2026)
- **Bounded Contexts:** `BC-013` (proveniência); `BC-010` (fila e telas dos lotes); `BC-012` (a pasta de saída)
- **Épico:** `EPIC-049` (#667); SPRINT-010
- **Requisitos:** `REQ-PROV-001`; de `REQ-SDR-004`, a parte de refazer (a de promover um perfil continua aberta)

## Contexto

O sistema já gravava um documento de proveniência por casamento e um por GeoTIFF (EPIC-026). Num lote real de 14 fotos, a corrente fechava em 11: as 3 que entraram pelo ajuste do mosaico não tinham o documento do casamento. O dispositivo saía sempre `cpu`, e a biblioteca da IA e a revisão do programa não apareciam. O documento do casamento só existia dentro da cascata, que pode ser apagada.

## Decisão

- **D1, o registro completo:** toda foto que entra na entrega tem o documento do casamento, também a do ajuste e a das vizinhas. Ele diz onde a IA rodou, a versão da biblioteca dela e a revisão do programa. Uma falha ao gravar o registro não tira a foto da entrega. O documento vai para a pasta de saída, em `relatorios/<foto>_georref.matching.provenance.json`. Os lotes antigos não são reescritos: o que falta é dito, e o dispositivo dos registros antigos não é mostrado, porque dizia sempre `cpu`.
- **D2, no banco:** `jobs.lot_origins` tem uma linha para cada coisa usada numa foto (fotografia, cena, terreno, máscara, modelo, perfis), com o SHA-256. Segue a cópia do lote (ADR-089). É por ela que o EPIC-061 vai saber se uma cena ainda está em uso.
- **D3, na tela:** o quadro "Origem", dentro de "Ver detalhes" da foto. Sem botão novo.
- **D4, o pacote de reprodução:** uma opção em "Baixar lote", feita na hora com o que ainda está na pasta do lote. Leva, de cada foto, o manifesto da tentativa, o casamento, a câmera, o veredito, os perfis e os registros, achados pelo SHA-256 do registro do GeoTIFF. Não leva fotografias, cenas, terreno nem modelos de IA: diz o nome, a origem, a licença e o SHA-256. Uma foto com algo faltando fica de fora, com o motivo. A tela diz quantas entram e esconde a opção quando não há nenhuma.
- **D5, refazer e conferir:** `ops lot-reproduce` (`lote-refazer.ps1`), em dois níveis:

  | Nível | O que refaz | Serve quando |
  |---|---|---|
  | `image` | o GeoTIFF, do casamento guardado | o arquivo tem o mesmo SHA-256, ou os mesmos pixels |
  | `matching` (`--matching`) | os pontos, com a mesma IA e a mesma cena | 95% da foto cai a até 5 m de onde caía |

  O limite de 5 m é provisório (`infra/reproduction-profiles`): ainda não foi medido com a placa de vídeo. O relatório diz as bibliotecas de quando a foto foi feita e as que mudaram. O que é refeito é apagado depois de comparado; `--keep` guarda.
- **D6, a tela:** refazer é um comando. Mandar refazer e ver o resultado na tela é do EPIC-062 (#604).

## Limites

- `step` é uma lista aberta: hoje `georeference` e `render`; a correção feita por uma pessoa (EPIC-062) será mais um.
- A busca do lugar e o mosaico relativo não entram na corrente de cada foto: ficam nos registros do lote.
- As máscaras não vão no pacote: são refeitas pelo perfil, e o relatório diz se saíram iguais (`same_mask`).
- Quando os arquivos do processamento são apagados, o pacote não pode mais ser feito.
- Se a cena usada foi recortada ou preparada, o SHA-256 é o do arquivo que o casamento leu.
