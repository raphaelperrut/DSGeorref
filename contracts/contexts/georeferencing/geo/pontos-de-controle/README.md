# GCPs tipados e versionados (EPIC-063, ADR-070)

`ground-control-points.schema.json` (1.0.0) descreve uma versão imutável dos GCPs de um par. O dono do contrato é o BC-011 (Revisão e Correção). O código fica em `georeferencing/domain/control_points`, ao lado da seleção do EPIC-052.

- **Versão 1:** vem da seleção (`<par>.gcps.json`, `gcp-selection` 1.0.0). Os pontos usados ficam `used`; os descartados ficam `discarded`, com o motivo da seleção.
- **Versões seguintes:** são feitas pelas mudanças do operador e apontam a anterior pelo SHA-256 (`previous_sha256`).
  - Mudanças permitidas: `moved`, `rejected` (com motivo), `reinstated`, `added` e `withdrawn` (só ponto do operador).
  - Nenhum ponto sai do conjunto.
  - O id de um ponto nunca muda.
  - Espaços, foto e candidato ficam os mesmos.
- **Espaços (ADR-041, REQ-CRS-001):** cada um declara CRS, ordem dos eixos e unidade.
  - `pixel`: a foto, com origem no canto superior esquerdo, coluna e linha.
  - `reference`: o CRS métrico de trabalho da referência.
  - `target`: o CRS do produto, por padrão EPSG:4674.
  - `discovery`: WGS 84, longitude e latitude.
  - `display`: EPSG:3857.
  - Só `pixel` e `reference` são medidos; os outros são derivados.
  - `transforms` guarda a cadeia: a homografia do candidato (pixel -> reference) e a operação pyproj de cada derivado (`always_xy`).
- **Proveniência:** origem, candidato, seleção, perfil, foto e referência (por SHA-256), quem e quando.

Exemplos (gerados pelos testes em `tests/geo/georeferencing/control_points/test_control_points.py`):
- `ground-control-points.example.json`: a versão 1 da seleção de exemplo.
- `ground-control-points-v2.example.json`: a versão 2, com um ponto movido, um rejeitado, um reintegrado e um acrescentado.

Aplicar uma versão nova (nova homografia, nova tentativa e SGV) é do fluxo de edição (ADR-048, SPEC-002), não deste contrato.
