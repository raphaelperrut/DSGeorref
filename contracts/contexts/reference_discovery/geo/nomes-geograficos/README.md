# Nomes geográficos

EPIC-099 Lote 4 (BC-005, ADR-076 D5). `ops relative-mosaic-names ARQUIVO --notes --policy --out` pega os nomes de lugar lidos nas fotos ainda sem posição e pergunta ao Banco de Nomes Geográficos do Brasil (IBGE) onde cada um fica. Grava `place-names` 1.0.0.

- Passa pela mesma busca segura das outras fontes, sob a política de `infra/sources/ibge-bngb/`. Só o nome sai do computador.
- Tira do nome o tipo de lugar (rio, córrego, fazenda) e só aceita o que tem o mesmo nome, não o que o contém.
- Um nome sem resposta é avisado e não para os outros: sem internet, o lote segue.
- Um nome sozinho não diz nada, porque se repete pelo país. Quem junta dois ou mais é o `ops relative-mosaic-notes`.
