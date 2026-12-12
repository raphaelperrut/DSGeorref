# Ortorretificação (BC-006, EPIC-111, ADR-062)

A ortofoto, feita com o modelo de câmera e o MDT, é o produto padrão de exportação sob uma
regra explícita. A homografia continua sendo o modelo canônico de estimação e verificação:
o SGV julga só ela, e ela é a reserva.

| Contrato | O que é |
|---|---|
| `camera-profile.schema.json` 1.0.0 | Como a foto foi tomada. `fixed`: a focal em pixels sai de `focal_mm × scan_dpi / 25,4` (o AST-10, em `infra/cameras/ast10-kc1b.json`, dá 3600 px). `estimated`: outro acervo estima a focal das fotos, dentro de `[min_px, max_px]`. Ponto principal no centro, sem distorção. |
| `ortho-profile.schema.json` 1.0.0 | Os limiares da regra do produto, provisórios (`infra/ortho-profiles/ortorretificacao-0.1.0.json`): relevo mínimo, altitude, inclinação, reprojeção, pontos e cobertura do MDT. |
| `camera-pose.schema.json` 1.0.0 | A pose ajustada de uma foto, em `<par>.camera.json` ao lado do candidato e ligada a ele por SHA-256 (o exemplo é sintético). |

**A regra**, na ordem em que é aplicada (`domain/camera/rule.py`). A primeira condição que
falha decide o produto e o motivo:

1. O SGV não aceitou a homografia: homografia (`homography_not_accepted`).
2. Não há MDT, ou ele não cobre o bastante da área: homografia (`dem_missing`).
3. O relevo fica abaixo do limiar: homografia (`relief_below_threshold`).
4. Alguma verificação da câmera falhou: homografia (`camera_implausible`).
5. Nenhuma falhou: ortofoto (`orthophoto`).

Só o produto escolhido é renderizado. A pose e a decisão ficam sempre registradas.

**Convenções do modelo pinhole** (`domain/camera/pinhole.py`):
- Mundo: (leste, norte, altura) em metros, no CRS do mapa da homografia.
- Câmera: a do OpenCV (x à direita, y para baixo, z no eixo óptico).
- Pixel como área (ADR-041), com o ponto principal na mesma convenção. Nada se desloca meio
  pixel.
- `to_ground` volta da foto ao terreno pela interseção iterativa do raio com o MDT.
