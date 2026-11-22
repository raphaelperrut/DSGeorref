# EPIC-041 — threat model (STORY-0244 / #144) e políticas fail-closed (STORY-0245 / #164)

Fonte verificável: `contracts/contexts/operations_audit/sec/threat-model-validado-scanning-e-testes-ofensivos/`
(`threat-model.json`, `network-exposure.json`, `fail-closed-matrix.json`). O teste
`test_epic_041_ameacas` falha se uma ameaça mitigada citar teste inexistente, ou se uma lacuna
não tiver issue dona. Este documento é o resumo legível.

## Escopo

Superfície existente em `23643a0`: identidade e autorização (BC-002), projetos, workspace e
assets (BC-003), backup e restore (BC-013), CI e dependências, transporte e manifestos de deploy.
Fontes externas (EPIC-027) ainda não existem e entram como fronteira futura (TB6).

## Resultado

| Status | Ameaças |
|---|---|
| Mitigada com evidência executável | 17 (T01–T08, T10–T14, T16–T19) |
| Lacuna, agendada neste épico | 5: T09 e T20 (#146), T21 (#147), T15 e T22 (#148) |
| Adiada para o dono | 2: T23 imagens assinadas (#816 / PR #1076), T24 SSRF e compra em fontes externas (#283) |

Todas as letras STRIDE aparecem, e todos os componentes têm ameaças avaliadas.

### Lacunas que viram trabalho

| Ameaça | Lacuna | Onde |
|---|---|---|
| T09 | Cadastro de asset sem limite de tamanho, nem política de tipo ou de arquivo hostil (REQ-EPIC-041) | #146 |
| T20 | Diretório de backup sem permissão restrita; contém hashes de senha e de token | #146 |
| T21 | Limite explícito de corpo de requisição não verificado | #147 |
| T15 | Sem análise estática (SAST) na CI | #148 |
| T22 | Rajadas de negação auditadas, mas sem regra de detecção nem runbook | #148 |

## REQ-NET-001 — exposição de rede

Ainda não existe manifesto de deploy de produção (pertence ao instalador, EPIC-108). A
política `network-exposure.json` e o verificador
`src/backend/dsgeorref/contexts/operations_audit/adapters/security/network_exposure.py` barram
qualquer Compose do repositório que publique banco, broker ou worker além do loopback, use
`network_mode: host` fora do ingress, ou exponha o ingress fora de porta TLS. Vale hoje para os
manifestos do benchmark BP-003 (nenhuma porta publicada) e valerá para os do instalador. O
transporte exige origem `https` (`WebPolicy`).

## Matriz fail-closed (#164)

A #164 reuniu as fatias #165 e #166: 25 requisitos.

| Situação | Requisitos |
|---|---|
| Evidência em runtime | REQ-AUTH-IMPL-001 a 010, REQ-FS-001 |
| Evidência contratual, runtime no épico dono | REQ-AIE-001 a 010 (EPIC-050, #412), REQ-ARTLAYOUT-010 (EPIC-026, #282) |
| Parcial | REQ-EPIC-041: suíte de arquivo malicioso no contrato e arquivos especiais no runtime; limites de ingestão em #146 |
| Adiado | REQ-SRC-002 e 003, para o gateway de fontes (EPIC-027, #283) |

Os testes de evidência contratual existiam, mas não rodavam na CI. Agora rodam no passo de
identidade, junto com o threat model.

## Riscos residuais

O threat model cobre a superfície de hoje. Cada épico que adicionar fronteira (jobs e workers,
fontes externas, IA, frontend de produto) deve acrescentar suas ameaças a `threat-model.json`.
O teste exige evidência ou issue dona para cada entrada.
