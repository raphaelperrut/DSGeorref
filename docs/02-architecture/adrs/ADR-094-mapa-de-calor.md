# ADR-094 — Mapa de calor do lote

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (D1 a D6 em 01/01/2027)
- **Bounded Contexts:** `BC-007` (a medida); `BC-012` (relatório, página e entrega)
- **Épico:** `EPIC-038` (#666); SPRINT-010
- **Requisitos:** `REQ-QUAL-003`, `REQ-QUAL-005`

## Contexto

O SGV dá um veredito por foto, e o relatório traz uma mediana e um P95. Nenhum dos dois diz em que parte da foto o encaixe é pior, nem onde ela foi esticada. As medidas de forma do SGV vêm da homografia, mas uma ortofoto não é feita por ela: é feita pela câmera e pelo terreno.

## Decisão

- **D1, duas camadas:** Precisão, em metros, que abre primeiro; e Deformação, em %, contra o tamanho típico da própria foto.
- **D2, mede-se o que gerou a GeoTIFF:** a câmera sobre o terreno, numa ortofoto; a homografia, nas outras.
- **D3, aviso:** na tela, só quando passa do limite de aceite do SGV. Os números vão sempre no relatório da foto.
- **D4, cores fixas:** os mesmos cortes em todos os lotes. Onde fotos se sobrepõem, aparece a pior. Sem ponto de controle perto, "sem medida".
- **D5, onde se vê:** um botão no fim do lote, e `mapa-de-calor.html` na entrega, que abre sem internet.
- **D6, lotes prontos:** só por comando do Owner, sem georreferenciar nada de novo.

Serve só para conferir: não entra no processamento nem no veredito (Owner, 28/12/2026).

## Implementação

- **Lote 1:** `ops lot-heat` mede cada foto pronta e grava `<foto>_georref.deformation.json` junto dos outros relatórios (contratos em `contracts/contexts/geometric_quality/geo/mapa-de-calor`). O casamento, a câmera e o terreno são os que a proveniência da foto diz, conferidos pelo SHA-256. Nenhuma imagem é aberta.
- A foto é dividida em 32 x 32 quadros. A deformação de um quadro é a área dele no terreno sobre a área que ocupa na foto. A precisão é a mediana do erro dos 5 pontos mais próximos, a até 10% do lado da foto; com menos de 3, fica sem medida (`infra/result-profiles/mapa-de-calor-0.1.0.json`).
- O erro de um ponto é a distância entre onde ele está na foto e de onde a GeoTIFF tira a posição dele no terreno. Entram os pontos que o casamento manteve, não só os de controle usados: são os mesmos que o SGV mede.
- O aviso usa as medidas de forma do veredito e, sobre o que gerou a GeoTIFF, a razão entre a maior e a menor escala em 90% da foto. Os extremos ficam fora porque, numa ortofoto, a escala de um quadro também acompanha a encosta em que ele está.
- `lote-calor.ps1` roda no fim de cada lote e sempre que a pasta de saída é refeita. Uma falha é dita e não para o lote. Num lote pronto: `lote-exportar.ps1 -Cascata PASTA -Automatica`.
- As fotos recusadas na revisão ficam fora do mapa.
- **Lote 2:** botão "Mapa de calor" no lote pronto, que abre `/lotes/<lote>/mapa-de-calor`. A tela mostra o próprio `mapa-de-calor.html` da pasta de saída (`GET /lots/{lotId}/heat-map`), para a tela e o arquivo nunca dizerem coisas diferentes. Ele abre isolado: sem acesso à sessão, à API nem à internet.
- Os números de cada foto ficam em "Ver detalhes", e vão para o banco com o resto do resultado. A foto fora do limite traz um aviso e entra no filtro "Com deformação".
- O diagnóstico denso sob demanda (REQ-QUAL-005) é o mesmo `ops lot-heat` com um perfil de até 128 x 128 quadros, em `--out`, sem mexer na entrega.

## Limites

- O erro é contra a imagem de referência, não contra pontos de campo.
- A mediana do mapa pode diferir um pouco da do relatório, que é a da homografia, antes da correção do relevo.
- Se a pasta de saída for movida ou apagada, os números continuam na tela; o mapa, não.
- Sem o casamento ou o projeto da câmera na pasta do lote, a foto fica sem mapa, e o motivo é dito.
