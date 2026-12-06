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
`dsgeorref ops quality-profile-init | register | retire | list | show | clone | promote`
(contrato da CLI 1.21.0). A promoção e as evidências que ela exige estão no README do
verificador, seção "Calibração e promoção".

## Clones auditados (Lote 3)

```bash
dsgeorref ops quality-profile-init CUSTOM --kind custom --id minha-instancia
dsgeorref ops quality-profile-clone CUSTOM --official infra/quality-profiles/official \
  --from sgv-aerofoto-historica@0.1.0 --id sgv-aerofoto-rigido \
  --set nonaffine_residual_m=20,80 --min-inliers 20 \
  --by NOME --reason "por que este projeto precisa de mais rigor"
```

- O clone é o documento do pai com o novo id e versão (padrão 1.0.0), a linhagem
  `custom` apontando para esse pai exato (id, versão e SHA-256), autor, data e
  justificativa, e só as mudanças pedidas.
- O pai precisa estar no registro oficial como candidato ou oficial, nunca aposentado.
- A regra de que um clone só aperta é conferida antes de gravar. Se o clone afrouxar
  qualquer coisa, nada é escrito e todos os motivos são listados (saída 3).
- Um registro custom só abre junto com o oficial (`--official`), e cada clone é
  conferido contra o pai **em toda leitura**, não só quando foi criado: um clone editado
  no disco é acusado mesmo com o log reescrito junto.
- Aposentar o pai não apaga os clones: eles continuam no registro custom, e o `list`
  mostra o estado do pai (`parent_state`).
