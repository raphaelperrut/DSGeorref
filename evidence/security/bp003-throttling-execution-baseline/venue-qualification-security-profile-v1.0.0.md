# Perfil provisório BC-002 para qualificação do venue BP-003

| Campo | Valor |
| --- | --- |
| ID | `bc002-bp003-venue-qualification` |
| Versão do artefato | `1.0.0` |
| Versão no runtime | `development-bc002-bp003-venue-qualification-v1.0.0` |
| Payload | [venue-qualification-security-profile-v1.0.0.json](venue-qualification-security-profile-v1.0.0.json) |
| SHA-256 dos bytes do JSON | `7aee2c95b924b7d1f05eb672d62bf41193fe801312726fefc32d0e125ae21eed` |
| Baseline testada | `914e03ec15ccb61559e9f107d368875b0c326136` |
| Responsável técnico pela preparação e validação | Security Engineer (Codex), BC-002 — Identidade e Controle de Acesso |
| Aprovação técnica independente | Pendente |

Entrada Security para TASK-0772 / STORY-0769 / ISSUE-0876, preparada sob a
[decisão do Project Owner na GitHub #104](https://github.com/raphaelperrut/DSGeorref/issues/104#issuecomment-7051181472).
A finalidade é exclusivamente startup/readiness durante a qualificação isolada
do venue BP-003, com PostgreSQL local e dados e credenciais sintéticos. Proibido
usar em ambiente compartilhado, produção, tráfego real ou benchmark. Os valores
são operacionais e provisórios, sem autoridade para parâmetros finais do AP-003
ou para calibrar throttling. O benchmark exige autorização posterior expressa
de Security e os gates próprios.

A baseline de referência vincula hardware BP-003 v2.1.0
(`c3600f36866839bf7b1117c32ac1630a17d32e84095c7e88fb8c49a1bb5593a5`)
e workload v2.0.1
(`20f8075330b539fe63b8de7365d792daddb0e6dc9d3cdbabc5d2677eace94aa3`).
Ambos constam como `PENDING_INDEPENDENT_REVIEW` no checkout.

## Parâmetros operacionais

- Argon2id com 65.536 KiB, três iterações, uma lane e um slot simultâneo por
  processo. A API do venue usa um processo. O trabalho Argon2id ativo reserva
  64 MiB de memória de KDF por vez, cerca de 3,125% do limite de 2 GiB da API,
  além do overhead do processo. Uma lane limita o paralelismo da KDF. O semáforo
  rejeita excesso sem espera e o verifier exige parâmetros PHC idênticos aos
  do perfil antes de executar. Esses limites preservam folga para startup e
  exercitam a alocação real sem inferir capacidade ou latência no venue.
- Senhas sintéticas entre 15 caracteres e 256 bytes. O mínimo supera os 12
  caracteres exigidos pelo schema HTTP de bootstrap. O teto limita a entrada
  entregue à KDF e comporta senhas de teste codificadas em UTF-8.
- Sessão ociosa de 300 s e absoluta de 1.800 s. O prazo ocioso curto reduz a
  janela de reutilização de uma credencial esquecida. O prazo absoluto positivo
  permite concluir a janela assistida de startup/readiness.
- PAT de 900 s, transação OIDC de 120 s e I/O de 2 s. Os campos são exigidos
  pelo schema. Os dois TTLs limitam a exposição se esses fluxos de teste
  forem habilitados, e o timeout limita espera nos consumidores desse campo.
  O perfil não concede permissões nem habilita OIDC.

ADR-028, AP-003 e BP-003 exigem Argon2id limitado, sessões opacas persistidas,
rotação e revogação, TLS/proveniência, CSRF, autorização e proteção contra
enumeração. As autoridades consultadas não fixam valores numéricos finais
de Argon2id/sessão. A chave de replay continua sujeita ao piso de 32 bytes do
AP-003 e deve permanecer distinta da chave de throttling.

## Binding para DevOps

Após aprovação independente de Security do ID, versão e digest acima e
verificação da assinatura OCI do PostgreSQL, materialize **os bytes exatos**
do JSON aprovado em `/run/venue/security-profile.json`. O `prepare` atual
grava nesse caminho a fixture histórica. DevOps deve efetuar a materialização
aprovada depois desse passo e antes de `mark-database` e `api`, ou adaptar o
materializador no próprio escopo operacional. Preserve a montagem somente
leitura no consumidor. Não encaminhe o wrapper da fixture, nem reserialize o
JSON. O runtime recebe exatamente

```sh
export DSGEOREF_IDENTITY_MODE=development
export DSGEOREF_IDENTITY_SECURITY_PROFILE=/run/venue/security-profile.json
```

Verifique o SHA-256 no container consumidor, antes do startup e após cada
rematerialização. Aborte em caso de divergência. Use o factory
`dsgeorref.contexts.identity_access.adapters.local_identity.asgi:create_development_app`
com um worker, TLS e origem exata `https://localhost:8443`, DSN PostgreSQL
loopback, política integrada e demais bindings do venue. O perfil separado
de throttling da configuração de desenvolvimento continua limitado a readiness.
Registre digest, versões, assinatura OCI, commit candidato e novo fingerprint
na evidência de qualificação de DevOps.

O prefixo `development-` e `approved: false` fazem parte do schema de
desenvolvimento. A aprovação independente de uso no venue deve referenciar os
bytes acima em registro externo ao JSON. Preserve a flag `false` após a
aprovação operacional. O runtime de produção rejeita este arquivo e o runtime
de desenvolvimento não verifica a decisão independente ou o digest. A
conferência dessas duas condições cabe ao materializador e à operação antes
de iniciar a API. A aprovação do perfil, por si só, não autoriza a qualificação.

## Reprodução da validação

Execute sobre PostgreSQL descartável em loopback com um banco
`local_identity_validation`, usando `IDENTITY_TEST_DSN` e
`IDENTITY_MIGRATION_DSN` apontados para esse mesmo banco. Os fixtures
aplicam as migrations existentes e apagam dados do schema de teste. Não
aponte para o banco do venue. Em PowerShell, a partir da raiz:

```powershell
$env:PYTHONPATH = "$(Resolve-Path src/backend);$(Resolve-Path tests/backend/identity_access/local_identity)"
$identity = 'tests/backend/identity_access/local_identity'
$evidence = 'evidence/security/bp003-throttling-execution-baseline'
.venv/Scripts/python.exe -X utf8 -m pytest -q -p no:cacheprovider --tb=short `
  "$evidence/validate_venue_qualification_profile.py" `
  "$identity/test_requirements.py::test_req_auth_impl_001" `
  "$identity/test_requirements.py::test_req_auth_impl_002" `
  "$identity/test_requirements.py::test_req_auth_impl_003" `
  "$identity/test_requirements.py::test_req_auth_impl_006" `
  "$identity/test_requirements.py::test_req_auth_impl_008" `
  "$identity/test_identity_requirements.py::test_session_expiration_is_audited_once" `
  "$identity/test_http.py::test_rejects_unauthorized_logout_without_mutation" `
  "$identity/test_http.py::test_pat_cannot_infer_target_session" `
  "$identity/test_development_surface.py::test_development_profile_cannot_enter_production"
```

Resultado em 2026-11-20, com Windows, CPython 3.12.10, PostgreSQL 16.14
descartável, cryptography 50.0.1, psycopg 3.3.6 e pytest 9.1.1:

```text
..........................                                               [100%]
26 passed in 37.74s
```

| Evidência | Resultado |
| --- | --- |
| JSON exato carregado pelo runtime e campos exigidos presentes | PASS |
| PHC m=65536/t=3/p=1, sais distintos, verificação positiva/negativa, incompatibilidade negada e bloqueio de hash e verify com slot ocupado | PASS |
| Startup de desenvolvimento com handshake TLS validado e resposta de readiness publicada | PASS local |
| Sessão opaca em cookie seguro, hashes persistidos, prazos aplicados, revogação confirmada no PostgreSQL e replay negado | PASS com o JSON exato |
| Rotação, expiração, ausência de PostgreSQL e autorização de sessão/PAT | PASS nos testes existentes de regressão |
| Origem e CSRF rejeitados sem revogação; usuário existente e ausente com mesmo status e corpo e sem cookie | PASS com o JSON exato |
| Campos ausentes/inválidos e marcações de aprovação incompatíveis rejeitados; o JSON exato é rejeitado em produção | PASS |

A proteção contra enumeração foi verificada por equivalência funcional
com fatos de guarda equivalentes. Não houve ensaio de latência, carga ou
benchmarks. O PostgreSQL 16 local serviu como fixture das invariantes.
O startup/readiness no venue Linux com PostgreSQL 18 assinado e Python
3.12.13 pertence à qualificação de DevOps.

Validação estática focal com Ruff passou. O alvo `make verify` executou
Ruff, mypy e o gate de arquitetura Python com
`make -o frontend-quality -o technical-tests -o integration-tests verify PYTHON=.venv/Scripts/python.exe`.
As suítes gerais de frontend, fundação e integração foram excluídas para
respeitar o recorte de testes focados.
