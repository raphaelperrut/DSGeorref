# ADR-078 — Relatórios com histórico e pacotes do lote

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (decisões e os dois lotes, 25/12/2026)
- **Owner normativo:** `ADR-078`, sob a ADR-050 (relatórios do mosaico) e a ADR-067 (resultado do lote)
- **Bounded Context:** `BC-012` — Resultados e Relatórios
- **Relacionadas:** ADR-073 e ADR-075 (mosaico e verificador), ADR-077 (espaço e limpeza)
- **Requisitos:** `REQ-RMR-001`; `REQ-RMR-003` no lote 2

## Contexto

O `LEIA-ME.txt` e o `resultados.html` eram regravados a cada rodada, e o que diziam antes se perdia. Nas 103 fotos do AST10-CG, o relatório das 94 precisou ser guardado à mão. E eles falavam das fotos, mas não de como elas se ligam.

## Decisão

- **D1, histórico:** cada relatório fica em `relatorios\relatorio-N`, como foi escrito, e nunca é regravado (`lot-report` 1.0.0).
  - Aponta o anterior pelo SHA-256 e diz quais fotos entraram, saíram ou mudaram de veredito, referência ou imagem.
  - Se nada mudou, não há relatório novo.
  - Na entrega fica sempre o atual, com a lista de todos.
  - Uma entrega anterior ao histórico tem o relatório dela copiado para `relatorios\anterior` antes de ser regravado.
  - Um relatório alterado ou sumido é avisado. Não é refeito.
  - O histórico e o mosaico são um extra: se não puderem ser lidos ou gravados, o relatório da entrega sai sem eles e avisa.
- **D2, o mosaico no relatório:** as partes, as ligações, o veredito do verificador e as fotos presas por uma sobreposição só. A posição no desenho é a da entrega; o mosaico não mede posição no terreno.
- **D3, mapa interativo** com níveis de detalhe (`REQ-RMR-002`): SPRINT-009, por decisão do Owner em 23/12/2026.
- **D4, pacotes (Owner, 25/12/2026; lote 2):** saem sozinhos no fim do lote; o principal é a entrega completa e leva sempre as GeoTIFFs; não há limite de tamanho, só a conferência do espaço em disco; as fotos originais e as cenas de satélite não entram, só nome, origem e hash, com a licença de cada fonte.

## Limites

- O histórico começa na primeira rodada com esta versão. O que se perdeu antes não volta.
- Os relatórios guardados descrevem as GeoTIFFs pelo SHA-256; não guardam cópia delas.
