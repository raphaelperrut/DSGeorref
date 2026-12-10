# Registro de casadores e ModelPacks (BC-009, EPIC-050)

Quais casadores a instância conhece, quais ModelPacks cada casador de IA pode usar e como
saber se um pack pode rodar aqui (ADR-017, ADR-051, ADR-052; REQ-AI-001, REQ-AI-013,
REQ-AIE-006, REQ-AIE-008).

- `matcher-registry.schema.json` 1.0.0: o registro. O oficial fica em
  `infra/ai/matcher-registry.json`.
- `contracts/domain/model-pack-manifest.schema.json` 2.0.0: o manifesto de um ModelPack
  (fica em `contracts/domain` porque é o modelo do ADR-052; a 2.0.0 substitui o esboço
  1.1.0, que não era usado por nenhum código).
- `modelpack-verification.schema.json` 1.0.0: o relatório do `ops modelpack-verify`.
- Exemplos em `examples/`. O pack de exemplo é fictício: dois arquivos pequenos de texto,
  só para mostrar o formato.
- Domínio: `src/ai/dsgeorref_ai/contexts/ai_recovery/domain/`. Comando:
  `src/ai/dsgeorref_ai/contexts/ai_recovery/adapters/modelpacks/commands.py`.

## O registro

Cada casador é uma capability do ProcessingPlan (`capability_id@versão` do catálogo
oficial, `infra/processing-plan/capability-catalog.json`).

| Casador | Tipo | Capability | Runtime | Opt-in | Packs pinados |
|---|---|---|---|---|---|
| `classico` | classic | `classico@1.0.0` | — | não | nenhum (não usa modelo) |
| `disk-lightglue` | ai | `ia-lightglue@1.0.0` | `onnxruntime` | sim | nenhum ainda (Lote 2) |

Regras que o domínio confere:
- ids de casador e capabilities não se repetem;
- sempre existe um casador clássico: a base clássica em CPU funciona sem modelo nenhum
  (REQ-AIE-006);
- casador clássico não tem runtime, pack nem opt-in;
- casador de IA declara o runtime e é opt-in: só roda quando alguém pede, com um pack
  pinado (ADR-052);
- um pack é pinado por id, versão e digest; o mesmo pack ou digest nunca aparece duas
  vezes;
- o status do pack é o ciclo de vida dele (REQ-AI-013): `provisional` (pode rodar, ainda
  não promovido), `promoted` ou `disabled` (fica registrado e nunca roda);
- só rodam packs com licença em `allowed_licenses` (hoje Apache-2.0, BSD-3-Clause e MIT).
  O SuperPoint fica de fora: a licença dele, que inclui os pesos, é restritiva.

## O manifesto do ModelPack (2.0.0)

Descreve os pesos arquivo por arquivo: nome simples (sem pasta), SHA-256, tamanho e o
endereço https de onde veio. `sha256` é o digest do pack: SHA-256 do JSON canônico dos
arquivos (`name`, `sha256` e `bytes`, ordenados por `name`, sem espaços). Um manifesto cujo
digest não confere com os próprios arquivos é recusado.

`signature` fica `null` até os ModelPacks assinados (EPIC-080). Até lá, a integridade vem
do digest pinado no registro. Os pesos nunca entram no repositório: são baixados uma vez,
à mão, e conferidos pelo hash. Nada é baixado em execução.

## `ops modelpack-verify MANIFEST --dir PASTA --registry ARQUIVO`

Confere, só lendo, se o pack pode rodar:

| Verificação | Passa quando |
|---|---|
| `matcher` | o registro conhece o casador do manifesto e ele é de IA |
| `runtime` | o pack é do runtime desse casador |
| `capability` | o pack declara a capability do casador |
| `license` | a licença está na lista permitida |
| `pin` | o registro pina este id e versão com este digest |
| `status` | o pin não está `disabled` |
| `files` | cada arquivo do manifesto está na pasta, com o SHA-256 e o tamanho declarados |

Toda verificação aparece no relatório, passando ou não, para que uma recusa sempre diga o
motivo. Saída: 0 quando o pack pode rodar; 3 quando alguma verificação falha ou o
manifesto ou o registro não cumprem o contrato; 1 quando um arquivo não pode ser lido.
