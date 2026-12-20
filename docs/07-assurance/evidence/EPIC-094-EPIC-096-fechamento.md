# Fechamento do EPIC-094 e do EPIC-096 por evidência

20/12/2026, SPRINT-007. Plano enxuto aprovado pelo Owner.

Os requisitos dos dois épicos já foram entregues por outros épicos. Este documento aponta o teste canônico de cada um. Nenhum código de produto muda.

## EPIC-094 — Registry e transformações de CRS (#511)

| Requisito | Entregue em | Teste canônico |
|---|---|---|
| REQ-CRS-001 espaços de coordenadas e ida e volta | EPIC-063 | `tests/geo/georeferencing/control_points/test_control_points.py::test_pixel_reference_target_discovery_coordinate_roundtrip` |
| REQ-CRS-002 ordem dos eixos explícita e normalizada | EPIC-093 | `tests/geo/reference_discovery/crs/test_crs_conventions.py::test_explicit_axis_order_and_adapter_normalization` |
| REQ-CRS-003 dupla precisão, tolerâncias com unidade | EPIC-093 | `tests/geo/reference_discovery/crs/test_crs_conventions.py::test_units_precision_tolerance_and_no_premature_rounding` |
| REQ-CRS-004 CRS de trabalho escolhido pela área | EPIC-093 | `tests/geo/reference_discovery/crs/test_crs_selection.py::test_aoi_aware_working_crs_selection_distortion_and_explanation` |
| REQ-CRS-005 CRS da referência fail-closed, operação e ida e volta | EPIC-058 | `tests/geo/reference_discovery/crs/test_reference_crs.py::test_reference_crs_fail_closed_metadata_area_operation_roundtrip` |
| REQ-CRS-006 saída técnica canônica e derivada web com lineage | EPIC-044 | `tests/geo/georeferencing/running/test_georef_render.py::test_technical_canonical_output_and_optional_web_derivative_lineage` |
| REQ-CRS-007 CRS negociado com o serviço e resposta validada | EPIC-058 | `tests/geo/reference_discovery/sources/test_stac.py::test_web_service_capability_crs_negotiation_and_actual_response_validation` |
| REQ-NATIVE-002 pyproj tipado governa CRS e operações | EPIC-002/021/022/026 (teste novo aqui) | `tests/geo/reference_discovery/crs/test_crs_conventions.py::test_req_native_002` |

O REQ-NATIVE-002 estava ACCEPTED desde a importação do SAR, mas o teste canônico `test_req_native_002` nunca tinha sido escrito. Ele entra neste PR e confere três coisas:

- nenhuma outra biblioteca de projeção (`osgeo`) é usada;
- não há fórmula de zona UTM feita à mão;
- uma reprojeção traz a operação do próprio pyproj, com a ida e volta abaixo de 1 cm.

## EPIC-096 — Seletor e validador de CRS (#513)

| Requisito | Entregue em | Teste canônico |
|---|---|---|
| REQ-CRS-004 | EPIC-093 | ver acima |
| REQ-CRS-005 | EPIC-058 | ver acima |
| REQ-CRS-006 | EPIC-044 | ver acima |
| REQ-CRS-007 | EPIC-058 | ver acima |

O seletor é o `crs-selection` 1.0.0 (ADR-072). O validador é o `assess` do EPIC-058 (CRS ausente, ambíguo, divergente, implausível ou com ida e volta ruim é recusado com o motivo).
