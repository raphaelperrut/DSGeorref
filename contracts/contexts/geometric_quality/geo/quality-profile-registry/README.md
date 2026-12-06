# Registro de QualityProfiles (BC-007, EPIC-025)

Um registro é uma pasta:

- `registry.json` (`registry.schema.json` 1.0.0): o log do ciclo de vida, só de
  acréscimo. Cada evento leva `chain`, o SHA-256 da cadeia do evento anterior seguida do
  JSON canônico do próprio evento; editar, apagar ou reordenar um evento passado quebra
  todas as cadeias seguintes.
- `profiles/<id>@<versão>.json`: um documento imutável (`sgv-profile` 2.0.0) por versão.
  O SHA-256 de cada documento é conferido contra o evento que o registrou.

| Registro | Evento | Efeito |
|---|---|---|
| `official` | `registered` | candidato |
| `official` | `promoted` | oficial; exige perfil calibrado e não provisório, e a evidência (o relatório de calibração que o perfil cita e a decisão do gate). A versão oficial anterior do mesmo id é aposentada |
| `custom` | `registered` | clone ativo |
| ambos | `retired` | aposentado; nada volta daqui |

O estado de um perfil nunca fica no documento: é sempre o resultado de reproduzir o log.

O registro oficial do projeto está em `infra/quality-profiles/official/`. Comandos:
`dsgeorref ops quality-profile-init | register | retire | list | show` (contrato da CLI
1.19.0). A promoção chega com as ferramentas de calibração (Lote 4).
