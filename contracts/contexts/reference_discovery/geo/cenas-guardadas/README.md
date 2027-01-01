# Cenas guardadas (EPIC-061, ADR-093)

As cenas que o sistema baixou ficam numa pasta só, `cenas-guardadas`, no disco dos lotes, e servem aos próximos:

| Lugar | O que é |
|---|---|
| `arquivos/<sha256>/<nome>` | o arquivo, pelo conteúdo; o mesmo conteúdo fica uma vez só |
| `registros/<SHA-256 do endereço>.json` | `stored-scene` 1.0.0: de onde veio, a cena, a licença |
| `usos/<sha256>/<marca do lote>.json` | `stored-scene-use` 1.0.0: um lote que usa o arquivo |

- A cena é escolhida pela busca como antes. Só depois se olha se cada arquivo dela já está guardado, pelo endereço.
- Um arquivo só é usado se a política de saída ainda aceita a oferta dele, se a licença deixa guardar e se o SHA-256 confere. Se não confere, sai e é baixado de novo.
- Na pasta do lote, o arquivo é outro nome do mesmo (hard link) e não ocupa de novo.
- Uma cena sai sozinha só quando falta disco e nenhum lote existente a usa. Em uso, só por ordem do administrador, e sai também da pasta dos lotes.
- No `acquisition-ledger`, uma cena assim é `provided`, e não `downloaded` (ADR-069 D7).
