# Runbook — rajada de negações (T22)

O monitor lê as negações auditadas pelo BC-002 numa janela de 5 minutos e compara com as
regras de `contracts/contexts/operations_audit/sec/threat-model-validado-scanning-e-testes-ofensivos/detection-rules.json`.

```bash
DSGEOREF_IDENTITY_DSN=... python -m \
  dsgeorref.contexts.operations_audit.adapters.security.denial_monitor
```

Agende a cada 5 minutos (cron ou timer do systemd) e trate o código de saída:

| Saída | Significado | Ação |
|---|---|---|
| 0 | Sem alerta | Nada |
| 2 | Alerta; uma linha JSON por regra disparada | Seguir este runbook |
| 1 | O monitor não conseguiu verificar (banco, regras inválidas) | Tratar como incidente de monitoramento: a detecção está desligada até corrigir |

O alerta traz só regra, severidade, chave (ação, motivo, alvo ou ator), contagem e janela.
Nenhuma credencial nem conteúdo de requisição sai do BC-002.

## Regras

| Regra | Chave | Limite inicial | Leitura provável |
|---|---|---|---|
| `denial_flood` (critical) | todas | 200 | Varredura ou ataque amplo |
| `operation_probe` | ação + motivo | 50 | Força bruta numa operação (ex.: `authenticate`) |
| `resource_probe` | recurso alvo | 20 | Alguém sondando um projeto específico |
| `actor_denials` | conta | 20 | Conta comprometida ou integração quebrada |

Os limites são iniciais para uma instância única. Recalibre com tráfego real, mudando a
versão do arquivo de regras.

## Resposta

1. **Confirmar.** Consulte `GET /api/v1/admin/audit` filtrando por ação ou ator e veja se as
   negações continuam. Um pico isolado depois de um deploy costuma ser cliente desatualizado.
2. **Conter sem apagar evidência.** As observações são append-only, não tente limpá-las.
   - `actor_denials`: revogue as sessões e os PATs da conta e fale com o dono.
   - `operation_probe` em `authenticate`: o throttling de login já bloqueia por conta.
     Bloqueie a origem no ingress se a rajada continuar.
   - `resource_probe`: revise os membros do projeto e quem tem papel nele.
   - `denial_flood`: avalie o modo drain (`POST /api/v1/admin/drain`) e o bloqueio no ingress.
3. **Seguir** o [runbook de incidente](RUNBOOK_INCIDENT.md) se houver indício de acesso
   indevido (negações seguidas de sucesso para o mesmo alvo ou ator).
4. **Registrar** causa, ação e ajuste de regra.
