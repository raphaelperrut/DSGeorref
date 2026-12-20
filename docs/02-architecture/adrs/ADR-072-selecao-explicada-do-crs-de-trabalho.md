# ADR-072 — Seleção explicada do CRS métrico de trabalho

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (decisões D1–D7 do EPIC-093, 20/12/2026)
- **Owner normativo:** `ADR-072`
- **Bounded Context:** `BC-005` — Descoberta de Referências (onde já mora o domínio de CRS do EPIC-058; o BC-006 pode usá-lo).
- **Relacionadas:** ADR-041 (CRS, espaços de coordenadas, ordem de eixos e precisão), ADR-070 (espaços dos GCPs)
- **Requisitos:** `REQ-CRS-002`, `REQ-CRS-003`, `REQ-CRS-004`

## Contexto

O REQ-CRS-001 (espaços de coordenadas) e o REQ-RAS-001 (validade raster) já estão aceitos. Faltavam três coisas:

- a ordem dos eixos garantida nas fronteiras (CRS-002);
- a precisão e as tolerâncias declaradas (CRS-003);
- a escolha do CRS de trabalho. Até aqui, cada lugar pegava a zona UTM WGS 84 do centro da área, sem registrar o motivo nem medir a distorção (CRS-004).

## Decisão

- **D1:** escopo = REQ-CRS-002, 003 e 004. O CRS-004 também é do EPIC-096 e fica pronto aqui.
- **D2 (Lote 2), CRS-002:** um só ponto cria transformações, sempre com `always_xy`; um teste de arquitetura recusa `Transformer` criado fora dele. Testes de fronteira: EPSG:4326 com latitude primeiro, GeoJSON e rasterio. Os contratos com coordenadas declaram CRS e eixos.
- **D3 (Lote 2), CRS-003:**
  - coordenadas de mapa em float64; float32 só em pixel, na fronteira do OpenCV;
  - toda tolerância declara espaço e unidade (`_m`, `_px`, `_deg`, `_ratio`);
  - arredondar só ao gravar documentos.
- **D4 (Lote 1), CRS-004:** seletor com o contrato `crs-selection` 1.0.0, que registra as candidatas, a escolhida e o motivo.
  - O perfil `crs-de-trabalho` 0.1.0 tem a família, o limite de distorção, a margem da área de uso e o CRS de entrega.
  - O EPSG:3857 nunca é CRS de trabalho.
  - Sem candidata, a seleção é recusada, com o motivo de cada uma.
- **D5 (Lote 3):** o seletor substitui as escolhas feitas à mão, e cada saída registra a seleção.
- **D6 (Lote 3):** benchmark com áreas sintéticas no Brasil, fixtures de eixos e o AST-10 refeito com o seletor.
- **D7:** a família do CRS de trabalho é **SIRGAS 2000 / UTM** (EPSG 31965 a 31985), coerente com a entrega em EPSG:4674.

## Notas de implementação (Lote 1)

- **Limite de distorção:** a proposta aprovada citava 1000 ppm. Com 1000 ppm, toda área que cruza a divisa de duas zonas perto do Equador era recusada (a borda de uma zona já fica perto de 970 ppm). O perfil provisório usa **2500 ppm** (1:400) e **3° de margem** sobre a área de uso de cada zona. Os números são do perfil e se calibram no benchmark do Lote 3.
- **Medição:** a distorção é o fator de escala do pyproj (`meridional_scale`; a projeção é conforme) numa grade 5 × 5 sobre a área.
- **Empate:** zonas N e S do mesmo fuso têm a mesma escala. O empate vai para o hemisfério da área e depois para o menor código.
- **Código:** domínio em `reference_discovery/domain/crs/selection.py`; medição em `reference_discovery/adapters/crs_selection.py`.

## Notas de implementação (Lote 2)

- **Eixos (REQ-CRS-002):** em vez de mover as ~20 transformações para um módulo só, o teste `test_explicit_axis_order_and_adapter_normalization` lê o código (AST) e exige `always_xy=True` em toda construção de `Transformer` e `TransformerGroup`, e nenhum `pyproj.transform`. O efeito é o mesmo: uma transformação nova sem ordem de eixos explícita quebra a suíte. O teste também confere as fronteiras: EPSG:4326 e EPSG:4674 (latitude primeiro pela autoridade) entram com x primeiro, o rasterio usa a mesma ordem, e a ida e volta da entrega fecha.
- **Precisão (REQ-CRS-003):** `test_units_precision_tolerance_and_no_premature_rounding` exige:
  - float32 só nos módulos de pixel (lista fechada no teste: pontos e grades do OpenCV, descritores, amostras de raster). Um northing SIRGAS 2000 / UTM em float32 erra até meio metro;
  - toda tolerância espacial dos perfis oficiais com a unidade no nome (`_m`, `_px`, `_deg`, `_ppm`, `_ratio`...) ou declarada na tabela do teste, com o espaço (5 casos: fator do resíduo e espaçamento dos GCPs, crescimento da área, limiar dos componentes, peso da resolução);
  - nenhum `round` nos adaptadores de transformação. Arredondar fica para quem grava documentos.

## Notas de implementação (Lote 3)

- **Uso (D5):** o único lugar que escolhia o CRS de trabalho à mão era o preparo das referências em CRS geográfico (`preparing.utm`, o mosaico MSS do Owner em EPSG:4674), que pegava a zona UTM WGS 84 do centro. Agora é `working_crs(box)`, pela seleção: SIRGAS 2000 / UTM. A seleção fica ao lado do raster como `<arquivo>.crs-selection.json`; área sem zona que sirva é recusada (`SceneError`, a cena fica de fora e o lote segue). As referências já projetadas (CBERS, TM, SPOT) continuam no CRS delas.
- **Benchmark (D6):** `infra/benchmarks/crs/benchmark-epic-093-crs.json`. Nove áreas: AST-10 (23S, 258 ppm), divisa 23/24 (1223 ppm), Equador (22N, 1374), Belém (22S, 718), Boa Vista (20N, 482), Acre (18S, 947), Noronha (25S, 362), Chuí (22S, 263) e uma faixa de 600 km recusada. No AST-10, o mesmo ponto em EPSG:32723 e em EPSG:31983 fica a 0,000 m (o pyproj trata SIRGAS 2000 e WGS 84 como coincidentes): a troca não move nada.

## Consequências

- O CRS de trabalho de cada área fica registrado com o motivo e pode ser conferido de volta (o documento é recalculado dos candidatos).
- Trocar a família, o limite ou a margem é versão nova do perfil, não mudança de código.
