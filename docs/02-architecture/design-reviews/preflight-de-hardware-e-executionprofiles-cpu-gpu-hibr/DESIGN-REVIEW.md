# EPIC-082 — preflight de hardware e ExecutionProfiles (STORY-0511 / #150, STORY-0512 / #151)

Contrato: `contracts/contexts/operations_audit/plt/preflight-de-hardware-e-executionprofiles-cpu-gpu-hibr/execution-profiles.json` (1.0.0).
Owner: BC-014. O Resource Governor (#178, BC-010) consome os perfis e orçamentos daqui; este
épico não cria uma segunda autoridade de admissão nem de lease (ADR-039).

## Modelo

| Peça | Onde | O que faz |
|---|---|---|
| Snapshot | `domain/hardware/model.py` | CPU (núcleos pela máscara de afinidade, que respeita container), memória, disco livre por diretório rotulado e GPU. Formato do `ResourceSnapshot` da API-010 |
| Estado da GPU | idem | `present`, `absent` (o `nvidia-smi` não existe) ou `probe_failed` (existe, mas falhou, travou ou respondeu algo inesperado). Falha nunca é tratada como ausência |
| ExecutionProfile | contrato | `cpu`, `gpu` ou `hybrid`, com mínimos de núcleos, memória e disco, orçamento de VRAM (GPU e híbrido), declaração de determinismo e política de fallback |
| Elegibilidade | `eligibility()` | Uma decisão por perfil: `available`, `reasonCode` do primeiro requisito não atendido e o fallback oferecido |
| Evidência | `operations.hardware_snapshots` | Snapshot e decisões gravados juntos, append-only (trigger), com a versão dos perfis |

## Regras

- **REQ-HW-001.** O catálogo precisa de um perfil base `cpu` sem requisito de GPU e sem fallback; sem ele o catálogo é recusado. O preflight não importa nenhuma biblioteca de GPU. `ready` no relatório é a elegibilidade desse perfil base.
- **Sem fallback silencioso.** Fallback é opcional por perfil, só pode apontar para um perfil `cpu` (um salto, sem cadeia nem ciclo) e exige `equivalence: same_algorithm_same_quality` e um motivo. A elegibilidade apenas *oferece* o fallback; trocar de perfil é decisão registrada de quem executa (Resource Governor).
- **REQ-SDR-003 (declaração).** Perfil `deterministic` não declara mais nada. Perfil `nondeterministic` declara `repeatability_probes ≥ 2` e `max_consensus_runs ≥ repeatability_probes`. A execução dos probes e do consenso fica com #284 e #412.
- **REQ-SCH-003 (orçamento).** GPU e híbrido declaram `min_devices` e `vram_budget_bytes`; só conta o dispositivo cuja VRAM total cobre o orçamento. Leases por dispositivo e residência em VRAM durante a execução ficam com #178 e #232.
- **Fail-closed.** Versão desconhecida, quantidade inválida, tipo de perfil desconhecido, GPU exigida num perfil `cpu` (ou ausente num `gpu`), fallback mal declarado: o catálogo não carrega e nada é avaliado.

## Códigos de motivo

`insufficient_cores`, `insufficient_memory`, `disk_unavailable`, `insufficient_disk`,
`gpu_probe_failed`, `gpu_absent`, `insufficient_gpu_devices`, `insufficient_vram`.

## Valores iniciais

Os mínimos e orçamentos do contrato são iniciais para uma instância única e devem ser
recalibrados com evidência de benchmark (BP-003), mudando a versão do arquivo.

## Persistência e backup

Schema `operations`, Alembic com tabela de versão própria. Os snapshots podem ser capturados
de novo a qualquer momento, então o schema não entra no backup (BC-013); restaurar uma instância
inclui rodar o preflight de novo.

## Exposição (STORY-0513 / #152)

| Superfície | Comportamento |
|---|---|
| `GET /api/v1/admin/resources` | `admin_resource:read`, só administradores (concessão de instância do EPIC-011), decidida pelo BC-002 a cada chamada; negações auditadas. Devolve o `ResourceSnapshot` do contrato congelado. Reaproveita o snapshot gravado nos últimos 60 s, então leituras repetidas não rodam o probe de novo. Falha de probe ou de banco responde `internal_error` sem dados parciais |
| `python -m dsgeorref.contexts.operations_audit.adapters.hardware.cli` | Preflight de instalação: imprime o relatório (recursos e uma decisão por perfil) e grava a evidência. Saída 0 se o perfil base de CPU cabe, 3 se não cabe, 1 se não conseguiu rodar (sem ecoar a conexão). Lê `DSGEOREF_IDENTITY_DSN`, `DSGEOREF_WORKSPACE_OBJECTS_DIR` e `DSGEOREF_BACKUP_DIR`; as migrações rodam antes |

A elegibilidade dos perfis não aparece no `GET /admin/resources`, porque o `ResourceSnapshot`
é fechado no contrato. Ela sai no comando de preflight e, na interface, pela #656. O
`GET /capabilities` pertence ao BC-004 e fica com o épico dono.

## Próximo lote

Lote 3 (#153): ameaças, autorização, saída hostil do `nvidia-smi`, QA e fechamento.
