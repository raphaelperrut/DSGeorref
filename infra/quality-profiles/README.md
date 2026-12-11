# QualityProfiles oficiais (EPIC-025)

`official/` é o registro oficial de QualityProfiles do projeto: `registry.json`, o log
encadeado do ciclo de vida, e `profiles/`, um documento imutável por versão (contrato em
`contracts/contexts/geometric_quality/geo/quality-profile-registry/`).

| Perfil | Estado | Observação |
|---|---|---|
| `sgv-aerofoto-historica@0.1.0` | candidato | provisório, sem calibração: a calibração do EPIC-024 (Lote 5) no AST-10 não encontrou candidatos dentro da tolerância; a 0.3.0 é a versão calibrada |
| `sgv-aerofoto-historica@0.3.0` | candidato | calibrado no AST-10 (EPIC-050, tolerância de 200 m, área útil pela máscara): nenhum falso aceite em `development` nem em `validation_protected`. Não promovido porque o corpus não tem holdout cego e o gate 2.0 não decide com ele |

O estado vem sempre do log, nunca desta tabela. Para conferir:

```bash
dsgeorref ops quality-profile-list infra/quality-profiles/official
```

Nada se edita à mão aqui: registrar, aposentar e promover passam pelos comandos
`ops quality-profile-*`, que só acrescentam eventos e conferem o registro inteiro antes
de gravar. Promover exige o relatório de calibração (`ops sgv-calibrate`) e a decisão
PROMOTE do `ops corpus-gate`; o caminho completo está no README do verificador.
