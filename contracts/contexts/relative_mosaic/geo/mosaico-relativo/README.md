# Mosaico relativo

EPIC-098 (BC-008, ADR-073, ADR-049, ADR-050; REQ-MOS-001, 003 e 006).

O `ops relative-mosaic` junta um conjunto de fotos num mosaico **sem georreferência**. É uma etapa opcional, depois do lote: só lê as fotos e grava numa pasta nova, então nada do que já foi publicado muda.

1. **Evidência:** cada par de fotos é casado (SIFT a 1/`work_scale`, razão de Lowe, MAGSAC). Só as sobreposições com `min_pair_inliers` ou mais valem.
2. **Grafo:** uma ponte única com menos de `min_bridge_inliers` é cortada. Cada componente com duas ou mais fotos vira um mosaico. Foto sem sobreposição fica de fora, com o motivo, e as outras seguem.
3. **Alinhamento global:** começa pela árvore geradora máxima a partir da foto mais conectada (a raiz) e termina pelos mínimos quadrados de todas as sobreposições de uma vez.
4. **Qualidade:** cada sobreposição é conferida contra a própria evidência (resíduo mediano em pixels de trabalho). Resíduo acima de `max_edge_residual_px` (deriva, ciclo que não fecha) ou foto dobrada recusam o componente, com o motivo.
5. **Raster:** resolução plena, sem CRS, nodata 0. Cada pixel vem da foto que o vê mais perto do centro dela, onde o relevo desloca menos. Nunca há mistura de fotos: a troca de foto é a costura. Overviews pela média.
6. **Proveniência por tile** (`tile_px`): a pilha de fotos que cobre o tile e quantos pixels cada uma deu. Com `--dense`, também o mapa por pixel (`fontes.tif`, 255 fora).
7. **Prévia** (`previa.jpg`): só ela pode parecer suavizada.

## Mosaico virtual e materialização (Lote 2)

- **O mosaico canônico é o documento** (`relative-mosaic` 1.1.0): caminho absoluto, SHA-256 e homografia de cada foto, tamanho da tela e regra das costuras (`materialization`). O raster é só uma materialização dele.
- **Fora da memória:** a materialização é feita tile a tile (`tile_px`). Para cada tile, só as fotos que chegam nele são abertas, e de cada uma só a janela necessária é lida.
- **Quota de disco** (`--quota-gb`, padrão 50): conferida antes de gravar qualquer coisa. O mapa por pixel também conta.
- **Retomada:** cada tile feito fica em `materializacao.json`, e `--resume` continua uma rodada interrompida.
- **`ops relative-mosaic-render`:** materializa o documento sob demanda.
  - `--tiles TX,TY ...`: só os tiles pedidos.
  - `--without FOTO`: a referência sem uma das fotos, feita só das outras (*leave-one-out*). É recusada se a foto aparecer em algum tile.
  - Antes de tudo, cada foto é conferida pelo SHA-256: se mudou, a materialização é recusada.
  - Grava `referencia.json` com o SHA-256 do documento, as fotos usadas e a proveniência.
- **Proveniência hierárquica:** por tile e por região de 4 × 4 tiles (`regions`). O mapa por pixel (`fontes.tif`, uint16, 65535 fora) só sai com `--dense`.

| Arquivo | O que é |
|---|---|
| `relative-mosaic-profile.schema.json` | o perfil (1.0.0) |
| `relative-mosaic.schema.json` | o `mosaico-relativo.json` (1.1.0) |
| `examples/relative-mosaic-profile.example.json` | igual ao perfil oficial `infra/mosaic-profiles/mosaico-relativo-0.1.0.json` |
