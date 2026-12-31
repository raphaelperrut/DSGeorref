# ADR-090 — Origem de cada foto entregue

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (D1 a D6 em 31/12/2026)
- **Bounded Contexts:** `BC-013` (proveniência); `BC-010` (fila e telas dos lotes); `BC-012` (a pasta de saída)
- **Épico:** `EPIC-049` (#667); SPRINT-010
- **Requisitos:** `REQ-PROV-001` e `REQ-SDR-004` (lote 2)

## Contexto

O sistema já gravava um documento de proveniência por casamento e um por GeoTIFF (EPIC-026). Num lote real de 14 fotos, a corrente fechava em 11: as 3 que entraram pelo ajuste do mosaico não tinham o documento do casamento. O dispositivo saía sempre `cpu`, e a biblioteca da IA e a revisão do programa não apareciam. O documento do casamento só existia dentro da cascata, que pode ser apagada.

## Decisão

- **D1, o registro completo:** toda foto que entra na entrega tem o documento do casamento, também a do ajuste e a das vizinhas. Ele diz onde a IA rodou, a versão da biblioteca dela e a revisão do programa. Uma falha ao gravar o registro não tira a foto da entrega. O documento vai para a pasta de saída, em `relatorios/<foto>_georref.matching.provenance.json`. Os lotes antigos não são reescritos: o que falta é dito, e o dispositivo dos registros antigos não é mostrado, porque dizia sempre `cpu`.
- **D2, no banco:** `jobs.lot_origins` tem uma linha para cada coisa usada numa foto (fotografia, cena, terreno, máscara, modelo, perfis), com o SHA-256. Segue a cópia do lote (ADR-089). É por ela que o EPIC-061 vai saber se uma cena ainda está em uso.
- **D3, na tela:** o quadro "Origem", dentro de "Ver detalhes" da foto. Sem botão novo.
- **D4 a D6, pacote de reprodução e refazer:** lote 2. Refazer é um comando do sistema; a parte de tela é do EPIC-062 (#604).

## Limites

- `step` é uma lista aberta: hoje `georeference` e `render`; a correção feita por uma pessoa (EPIC-062) será mais um.
- A busca do lugar e o mosaico relativo não entram na corrente de cada foto: ficam nos registros do lote.
- Se a cena usada foi recortada ou preparada, o SHA-256 é o do arquivo que o casamento leu.
