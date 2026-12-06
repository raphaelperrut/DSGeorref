# QualityProfiles oficiais (EPIC-025)

`official/` é o registro oficial de QualityProfiles do projeto: `registry.json`, o log
encadeado do ciclo de vida, e `profiles/`, um documento imutável por versão (contrato em
`contracts/contexts/geometric_quality/geo/quality-profile-registry/`).

| Perfil | Estado | Observação |
|---|---|---|
| `sgv-aerofoto-historica@0.1.0` | candidato | provisório, sem calibração: a calibração do EPIC-024 (Lote 5) no AST-10 não encontrou candidatos dentro da tolerância; segue assim até o casador do EPIC-050 (#412) |

O estado vem sempre do log, nunca desta tabela. Para conferir:

```bash
dsgeorref ops quality-profile-list infra/quality-profiles/official
```

Nada se edita à mão aqui: registrar, aposentar e promover passam pelos comandos
`ops quality-profile-*`, que só acrescentam eventos e conferem o registro inteiro antes
de gravar. Promover exige o relatório de calibração (`ops sgv-calibrate`) e a decisão
PROMOTE do `ops corpus-gate`; o caminho completo está no README do verificador. A
calibração real deste perfil é item do EPIC-050 (#412).
