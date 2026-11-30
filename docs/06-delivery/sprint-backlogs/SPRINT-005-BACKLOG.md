# SPRINT-005 — Backlog implementável

- **Sprint:** `SPRINT-005`
- **Histórias:** `127`
- **Épicos:** `16`

## Antes das histórias: spike classic-first

O sprint começa pelo spike [#1127](https://github.com/raphaelperrut/DSGeorref/issues/1127), de 3 dias: o matching clássico funciona no acervo real? Os limiares de *go/no-go* são fixados no planejamento, antes de rodar o spike. Se o resultado for *no-go*, um ADR revisa o ADR-051 e este backlog é refinado antes das histórias de EPIC-023 e EPIC-024.

## Histórias por épico

### EPIC-021 — corpus versionado com décadas e condições distintas

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0115` | `ISSUE-0225` | `TASK-0115` | Arquiteto | STORY-0030 |
| `STORY-0116` | `ISSUE-0226` | `TASK-0116` | Geoprocessamento | STORY-0723, STORY-0724 |
| `STORY-0117` | `ISSUE-0227` | `TASK-0117` | Geoprocessamento | STORY-0115 |
| `STORY-0118` | `ISSUE-0228` | `TASK-0118` | Geoprocessamento | STORY-0115 |
| `STORY-0119` | `ISSUE-0229` | `TASK-0119` | Geoprocessamento | STORY-0115 |
| `STORY-0120` | `ISSUE-0230` | `TASK-0120` | QA | STORY-0116, STORY-0117, STORY-0118, STORY-0119 |
| `STORY-0121` | `ISSUE-0231` | `TASK-0121` | Reviewer | STORY-0120 |
| `STORY-0723` | `ISSUE-0833` | `TASK-0723` | Geoprocessamento | STORY-0115 |
| `STORY-0724` | `ISSUE-0834` | `TASK-0724` | Geoprocessamento | STORY-0115 |

### EPIC-022 — busca provável greenfield validada

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0122` | `ISSUE-0232` | `TASK-0122` | Arquiteto | STORY-0121 |
| `STORY-0123` | `ISSUE-0233` | `TASK-0123` | Geoprocessamento | STORY-0725, STORY-0726, STORY-0727, STORY-0728 |
| `STORY-0124` | `ISSUE-0234` | `TASK-0124` | Geoprocessamento | STORY-0122 |
| `STORY-0125` | `ISSUE-0235` | `TASK-0125` | Geoprocessamento | STORY-0122 |
| `STORY-0126` | `ISSUE-0236` | `TASK-0126` | Geoprocessamento | STORY-0122 |
| `STORY-0127` | `ISSUE-0237` | `TASK-0127` | QA | STORY-0123, STORY-0124, STORY-0125, STORY-0126 |
| `STORY-0128` | `ISSUE-0238` | `TASK-0128` | Reviewer | STORY-0127 |
| `STORY-0725` | `ISSUE-0835` | `TASK-0725` | Geoprocessamento | STORY-0122 |
| `STORY-0726` | `ISSUE-0836` | `TASK-0726` | Geoprocessamento | STORY-0122 |
| `STORY-0727` | `ISSUE-0837` | `TASK-0727` | Geoprocessamento | STORY-0122 |
| `STORY-0728` | `ISSUE-0838` | `TASK-0728` | Geoprocessamento | STORY-0122 |

### EPIC-023 — correspondências e estimação robusta da homografia projetiva validadas

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0129` | `ISSUE-0239` | `TASK-0129` | Arquiteto | STORY-0121 |
| `STORY-0130` | `ISSUE-0240` | `TASK-0130` | Geoprocessamento | STORY-0129 |
| `STORY-0131` | `ISSUE-0241` | `TASK-0131` | Geoprocessamento | STORY-0129 |
| `STORY-0132` | `ISSUE-0242` | `TASK-0132` | Geoprocessamento | STORY-0129 |
| `STORY-0133` | `ISSUE-0243` | `TASK-0133` | Geoprocessamento | STORY-0129 |
| `STORY-0134` | `ISSUE-0244` | `TASK-0134` | QA | STORY-0130, STORY-0131, STORY-0132, STORY-0133 |
| `STORY-0135` | `ISSUE-0245` | `TASK-0135` | Reviewer | STORY-0134 |

### EPIC-024 — Strong Geometric Verifier fail-closed para homografia projetiva, QualityProfiles e Image Deformation Profile

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0136` | `ISSUE-0246` | `TASK-0136` | Arquiteto | STORY-0128, STORY-0135 |
| `STORY-0137` | `ISSUE-0247` | `TASK-0137` | Geoprocessamento | STORY-0729, STORY-0730, STORY-0731 |
| `STORY-0138` | `ISSUE-0248` | `TASK-0138` | Geoprocessamento | STORY-0136 |
| `STORY-0139` | `ISSUE-0249` | `TASK-0139` | Geoprocessamento | STORY-0136 |
| `STORY-0140` | `ISSUE-0250` | `TASK-0140` | Geoprocessamento | STORY-0136 |
| `STORY-0141` | `ISSUE-0251` | `TASK-0141` | QA | STORY-0137, STORY-0138, STORY-0139, STORY-0140 |
| `STORY-0142` | `ISSUE-0252` | `TASK-0142` | Reviewer | STORY-0141 |
| `STORY-0729` | `ISSUE-0839` | `TASK-0729` | Geoprocessamento | STORY-0136 |
| `STORY-0730` | `ISSUE-0840` | `TASK-0730` | Geoprocessamento | STORY-0136 |
| `STORY-0731` | `ISSUE-0841` | `TASK-0731` | Geoprocessamento | STORY-0136 |

### EPIC-025 — registry, calibração, benchmark e lifecycle de QualityProfiles oficiais/customizados

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0143` | `ISSUE-0253` | `TASK-0143` | Arquiteto | STORY-0121, STORY-0142 |
| `STORY-0144` | `ISSUE-0254` | `TASK-0144` | Geoprocessamento | STORY-0143 |
| `STORY-0145` | `ISSUE-0255` | `TASK-0145` | Geoprocessamento | STORY-0143 |
| `STORY-0146` | `ISSUE-0256` | `TASK-0146` | Geoprocessamento | STORY-0143 |
| `STORY-0147` | `ISSUE-0257` | `TASK-0147` | Geoprocessamento | STORY-0143 |
| `STORY-0148` | `ISSUE-0258` | `TASK-0148` | QA | STORY-0144, STORY-0145, STORY-0146, STORY-0147 |
| `STORY-0149` | `ISSUE-0259` | `TASK-0149` | Reviewer | STORY-0148 |

### EPIC-026 — artefatos e lineage

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0150` | `ISSUE-0260` | `TASK-0150` | Arquiteto | STORY-0142, STORY-0061 |
| `STORY-0151` | `ISSUE-0261` | `TASK-0151` | Geoprocessamento | STORY-0732, STORY-0733, STORY-0734 |
| `STORY-0152` | `ISSUE-0262` | `TASK-0152` | Geoprocessamento | STORY-0150 |
| `STORY-0153` | `ISSUE-0263` | `TASK-0153` | Geoprocessamento | STORY-0150 |
| `STORY-0154` | `ISSUE-0264` | `TASK-0154` | Geoprocessamento | STORY-0150 |
| `STORY-0155` | `ISSUE-0265` | `TASK-0155` | QA | STORY-0151, STORY-0152, STORY-0153, STORY-0154 |
| `STORY-0156` | `ISSUE-0266` | `TASK-0156` | Reviewer | STORY-0155 |
| `STORY-0732` | `ISSUE-0842` | `TASK-0732` | Geoprocessamento | STORY-0150 |
| `STORY-0733` | `ISSUE-0843` | `TASK-0733` | Geoprocessamento | STORY-0150 |
| `STORY-0734` | `ISSUE-0844` | `TASK-0734` | Geoprocessamento | STORY-0150 |

### EPIC-027 — gateway de fontes, proteção SSRF, estados de disponibilidade e bloqueio de compra

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0157` | `ISSUE-0267` | `TASK-0157` | Arquiteto | STORY-0025, STORY-0249 |
| `STORY-0158` | `ISSUE-0268` | `TASK-0158` | Geoprocessamento | STORY-0157 |
| `STORY-0159` | `ISSUE-0269` | `TASK-0159` | Geoprocessamento | STORY-0157 |
| `STORY-0160` | `ISSUE-0270` | `TASK-0160` | Geoprocessamento | STORY-0157 |
| `STORY-0161` | `ISSUE-0271` | `TASK-0161` | Geoprocessamento | STORY-0157 |
| `STORY-0162` | `ISSUE-0272` | `TASK-0162` | QA | STORY-0158, STORY-0159, STORY-0160, STORY-0161 |
| `STORY-0163` | `ISSUE-0273` | `TASK-0163` | Reviewer | STORY-0162 |

### EPIC-028 — benchmarks por período, sensor e perfil de qualidade

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0164` | `ISSUE-0274` | `TASK-0164` | Arquiteto | STORY-0142 |
| `STORY-0165` | `ISSUE-0275` | `TASK-0165` | Geoprocessamento | STORY-0735, STORY-0736, STORY-0737 |
| `STORY-0166` | `ISSUE-0276` | `TASK-0166` | Geoprocessamento | STORY-0164 |
| `STORY-0167` | `ISSUE-0277` | `TASK-0167` | Geoprocessamento | STORY-0164 |
| `STORY-0168` | `ISSUE-0278` | `TASK-0168` | Geoprocessamento | STORY-0164 |
| `STORY-0169` | `ISSUE-0279` | `TASK-0169` | QA | STORY-0165, STORY-0166, STORY-0167, STORY-0168 |
| `STORY-0170` | `ISSUE-0280` | `TASK-0170` | Reviewer | STORY-0169 |
| `STORY-0735` | `ISSUE-0845` | `TASK-0735` | Geoprocessamento | STORY-0164 |
| `STORY-0736` | `ISSUE-0846` | `TASK-0736` | Geoprocessamento | STORY-0164 |
| `STORY-0737` | `ISSUE-0847` | `TASK-0737` | Geoprocessamento | STORY-0164 |

### EPIC-029 — etapas/capacidades canônicas e ProcessingPlan reproduzível

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0171` | `ISSUE-0281` | `TASK-0171` | Arquiteto | STORY-0020, STORY-0030, STORY-0121 |
| `STORY-0172` | `ISSUE-0282` | `TASK-0172` | Geoprocessamento | STORY-0171 |
| `STORY-0173` | `ISSUE-0283` | `TASK-0173` | Geoprocessamento | STORY-0171 |
| `STORY-0174` | `ISSUE-0284` | `TASK-0174` | Geoprocessamento | STORY-0171 |
| `STORY-0175` | `ISSUE-0285` | `TASK-0175` | Geoprocessamento | STORY-0171 |
| `STORY-0176` | `ISSUE-0286` | `TASK-0176` | QA | STORY-0172, STORY-0173, STORY-0174, STORY-0175 |
| `STORY-0177` | `ISSUE-0287` | `TASK-0177` | Reviewer | STORY-0176 |

### EPIC-030 — taxonomia versionada de falhas, evidências, remediações seguras e contratos de resultado por imagem

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0178` | `ISSUE-0288` | `TASK-0178` | Arquiteto | STORY-0142, STORY-0020 |
| `STORY-0179` | `ISSUE-0289` | `TASK-0179` | Geoprocessamento | STORY-0178 |
| `STORY-0180` | `ISSUE-0290` | `TASK-0180` | Geoprocessamento | STORY-0178 |
| `STORY-0181` | `ISSUE-0291` | `TASK-0181` | Geoprocessamento | STORY-0178 |
| `STORY-0182` | `ISSUE-0292` | `TASK-0182` | Geoprocessamento | STORY-0178 |
| `STORY-0183` | `ISSUE-0293` | `TASK-0183` | QA | STORY-0179, STORY-0180, STORY-0181, STORY-0182 |
| `STORY-0184` | `ISSUE-0294` | `TASK-0184` | Reviewer | STORY-0183 |

### EPIC-065 — taxonomia de retry técnico, orçamento, backoff, idempotência e PlanVariants algorítmicos

Movido da SPRINT-004 em 29/11: o retry por tipo de erro usa a taxonomia de falhas do EPIC-030, e os PlanVariants precisam do ProcessingPlan (EPIC-029) e das rejeições do SGV (EPIC-024).

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0404` | `ISSUE-0514` | `TASK-0404` | Arquiteto | STORY-0074, STORY-0081 |
| `STORY-0405` | `ISSUE-0515` | `TASK-0405` | Backend | STORY-0404 |
| `STORY-0406` | `ISSUE-0516` | `TASK-0406` | Backend | STORY-0404 |
| `STORY-0407` | `ISSUE-0517` | `TASK-0407` | Backend | STORY-0404 |
| `STORY-0408` | `ISSUE-0518` | `TASK-0408` | DevOps | STORY-0404 |
| `STORY-0409` | `ISSUE-0519` | `TASK-0409` | QA | STORY-0405, STORY-0406, STORY-0407, STORY-0408 |
| `STORY-0410` | `ISSUE-0520` | `TASK-0410` | Reviewer | STORY-0409 |

### EPIC-044 — OutputProfile, COG canônico, preservação de resolução e validação da grade

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0261` | `ISSUE-0371` | `TASK-0261` | Arquiteto | STORY-0142, STORY-0061 |
| `STORY-0262` | `ISSUE-0372` | `TASK-0262` | Geoprocessamento | STORY-0261 |
| `STORY-0263` | `ISSUE-0373` | `TASK-0263` | Geoprocessamento | STORY-0261 |
| `STORY-0264` | `ISSUE-0374` | `TASK-0264` | Geoprocessamento | STORY-0261 |
| `STORY-0265` | `ISSUE-0375` | `TASK-0265` | Geoprocessamento | STORY-0261 |
| `STORY-0266` | `ISSUE-0376` | `TASK-0266` | QA | STORY-0262, STORY-0263, STORY-0264, STORY-0265 |
| `STORY-0267` | `ISSUE-0377` | `TASK-0267` | Reviewer | STORY-0266 |

### EPIC-045 — máscara analítica adaptativa, preview/correção, área útil separada da saída e preservação de metadados marginais

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0268` | `ISSUE-0378` | `TASK-0268` | Arquiteto | STORY-0121, STORY-0135, STORY-0267 |
| `STORY-0269` | `ISSUE-0379` | `TASK-0269` | Geoprocessamento | STORY-0268 |
| `STORY-0270` | `ISSUE-0380` | `TASK-0270` | Geoprocessamento | STORY-0268 |
| `STORY-0271` | `ISSUE-0381` | `TASK-0271` | Geoprocessamento | STORY-0268 |
| `STORY-0272` | `ISSUE-0382` | `TASK-0272` | Geoprocessamento | STORY-0268 |
| `STORY-0273` | `ISSUE-0383` | `TASK-0273` | QA | STORY-0269, STORY-0270, STORY-0271, STORY-0272 |
| `STORY-0274` | `ISSUE-0384` | `TASK-0274` | Reviewer | STORY-0273 |

### EPIC-046 — ArtifactSet imutável, staging e publicação atômica

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0275` | `ISSUE-0385` | `TASK-0275` | Arquiteto | STORY-0156, STORY-0267, STORY-0061 |
| `STORY-0276` | `ISSUE-0386` | `TASK-0276` | Geoprocessamento | STORY-0275 |
| `STORY-0277` | `ISSUE-0387` | `TASK-0277` | Geoprocessamento | STORY-0275 |
| `STORY-0278` | `ISSUE-0388` | `TASK-0278` | Geoprocessamento | STORY-0275 |
| `STORY-0279` | `ISSUE-0389` | `TASK-0279` | Geoprocessamento | STORY-0275 |
| `STORY-0280` | `ISSUE-0390` | `TASK-0280` | QA | STORY-0276, STORY-0277, STORY-0278, STORY-0279 |
| `STORY-0281` | `ISSUE-0391` | `TASK-0281` | Reviewer | STORY-0280 |

### EPIC-047 — matching coarse-to-fine, tiles, reconciliação de coordenadas e refinamento em resolução adequada

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0282` | `ISSUE-0392` | `TASK-0282` | Arquiteto | STORY-0121, STORY-0135, STORY-0109 |
| `STORY-0283` | `ISSUE-0393` | `TASK-0283` | Geoprocessamento | STORY-0282 |
| `STORY-0284` | `ISSUE-0394` | `TASK-0284` | Geoprocessamento | STORY-0282 |
| `STORY-0285` | `ISSUE-0395` | `TASK-0285` | Geoprocessamento | STORY-0282 |
| `STORY-0286` | `ISSUE-0396` | `TASK-0286` | Geoprocessamento | STORY-0282 |
| `STORY-0287` | `ISSUE-0397` | `TASK-0287` | QA | STORY-0283, STORY-0284, STORY-0285, STORY-0286 |
| `STORY-0288` | `ISSUE-0398` | `TASK-0288` | Reviewer | STORY-0287 |

### EPIC-048 — extração opcional de metadados marginais com confiança, revisão e lineage

| História | Issue | Task | Papel | Dependências |
|---|---|---|---|---|
| `STORY-0289` | `ISSUE-0399` | `TASK-0289` | Arquiteto | STORY-0274, STORY-0061 |
| `STORY-0290` | `ISSUE-0400` | `TASK-0290` | Geoprocessamento | STORY-0289 |
| `STORY-0291` | `ISSUE-0401` | `TASK-0291` | Geoprocessamento | STORY-0289 |
| `STORY-0292` | `ISSUE-0402` | `TASK-0292` | Geoprocessamento | STORY-0289 |
| `STORY-0293` | `ISSUE-0403` | `TASK-0293` | Geoprocessamento | STORY-0289 |
| `STORY-0294` | `ISSUE-0404` | `TASK-0294` | QA | STORY-0290, STORY-0291, STORY-0292, STORY-0293 |
| `STORY-0295` | `ISSUE-0405` | `TASK-0295` | Reviewer | STORY-0294 |
