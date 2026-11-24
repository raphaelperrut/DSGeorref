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
| Mitigada com evidência executável | 28 (T01–T22, T25–T30) |
| Lacuna | nenhuma |
| Adiada para o dono | 2: T23 imagens assinadas (#816 / PR #1076), T24 SSRF e compra em fontes externas (#283) |

Todas as letras STRIDE aparecem, e todos os componentes têm ameaças avaliadas.

### Lacunas fechadas no Lote 2 (#146, #147)

| Ameaça | Controle |
|---|---|
| T09 arquivo hostil | O ingest copia no máximo `DSGEOREF_WORKSPACE_MAX_ASSET_BYTES` (padrão 8 GiB), inclusive se o arquivo crescer durante a cópia. O conteúdo só é copiado e hasheado, nunca interpretado nem descompactado. A cópia só é publicada depois que o scanner (`DSGEOREF_WORKSPACE_SCANNER`) aprova; sem scanner, ou com scanner em falha, o cadastro é recusado e nada é publicado |
| T20 backup legível | A raiz de backup é forçada para 0700, precisa pertencer ao usuário do serviço e não pode ser symlink; execuções parciais nascem 0700 |
| T21 corpo excessivo | Toda rota lê no máximo 256 KiB. Content-Length declarado acima, duplicado ou inválido, e corpo em partes acima do limite, são recusados com `validation_failed` antes do roteamento |

### Lacunas fechadas no Lote 3 (#148)

| Ameaça | Controle |
|---|---|
| T15 sem SAST | Bandit 1.9.4 (fixado em `requirements-validation.txt`) roda no `make verify` sobre o código de produção e quebra o build. Cada supressão é um `nosec` de linha com a justificativa ao lado. O código de produção não usa mais `assert`, que some com `python -O` |
| T22 rajadas não percebidas | Regras versionadas (`detection-rules.json`) sobre as negações auditadas pelo BC-002: inundação, sondagem de operação, de recurso e de conta. O monitor sai com 2 quando há alerta e com 1 quando não consegue verificar, sem vazar credenciais. Resposta em [RUNBOOK_DENIAL_BURST.md](../../../05-operations/RUNBOOK_DENIAL_BURST.md) |

O BC-002 expõe só a contagem agregada (`denial_counts`); o BC-014 não lê a tabela privada
de observações.

### Scanner

O scanner é um comando externo, chamado com o caminho da cópia temporária, sem shell.
Saída 0 é limpo, 1 é detecção (convenção do ClamAV), qualquer outra coisa é falha e
recusa o cadastro. Exemplo com ClamAV: `DSGEOREF_WORKSPACE_SCANNER="clamdscan --fdpass --no-summary"`
(`--fdpass` porque a cópia temporária é 0600). Em desenvolvimento, ligar um comando que
sempre aprova é decisão explícita de quem configura o ambiente.

### Suíte ofensiva (#147)

`tests/security/contexts/operations_audit/threat-model-validado-scanning-e-testes-ofensivos/test_offensive.py`
ataca todas as rotas do app de desenvolvimento: sem credencial ou com token forjado, com
corpo excessivo ou em partes, e com JSON malformado, profundo ou com operadores. A lista de
rotas é fixa no teste, então uma rota nova precisa entrar na suíte.

O `DELETE /auth/session` respondia 500 a pré-condições ausentes porque o contrato não tinha
código de validação. Corrigido no Lote 3 com aprovação do Owner; a suíte não tem mais exceção.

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
| Evidência em runtime | REQ-AUTH-IMPL-001 a 010, REQ-FS-001, REQ-EPIC-041 |
| Evidência contratual, runtime no épico dono | REQ-AIE-001 a 010 (EPIC-050, #412), REQ-ARTLAYOUT-010 (EPIC-026, #282) |
| Adiado | REQ-SRC-002 e 003, para o gateway de fontes (EPIC-027, #283) |

Os testes de evidência contratual existiam, mas não rodavam na CI. Agora rodam no passo de
identidade, junto com o threat model.

### Preflight de hardware (EPIC-082, #153)

Nova fronteira TB7, da API para ferramentas do host (`nvidia-smi`). T25 a T30 cobrem saída
hostil, travamento ou inundação de saída, injeção de comando, leitura por quem não é
administrador e repetição do probe em loop, adulteração da evidência e perfis adulterados
que permitiriam fallback silencioso. Todas mitigadas com evidência executável.

## Encerramento do EPIC-041

- Threat model sem lacunas: 22 ameaças mitigadas com evidência executável, 2 adiadas para os donos (#816, #283).
- Matriz fail-closed com 25 requisitos resolvidos (#164).
- Suíte ofensiva sobre todas as rotas, SAST e detecção na CI.
- Contrato do `DELETE /auth/session` corrigido: pré-condição malformada passa a `validation_failed` (422), revisão desatualizada a `precondition_failed` (412) e conflito de idempotência a `conflict` (409), em vez de 500.

## Riscos residuais

O threat model cobre a superfície de hoje. Cada épico que adicionar fronteira (jobs e workers,
fontes externas, IA, frontend de produto) deve acrescentar suas ameaças a `threat-model.json`.
O teste exige evidência ou issue dona para cada entrada.
