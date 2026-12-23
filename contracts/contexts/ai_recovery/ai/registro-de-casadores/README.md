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
- `modelpack-probe.schema.json` 1.0.0 (Lote 2): o relatório do `ops modelpack-probe`.
- `escalation.schema.json` 1.2.0 (EPIC-050 Lote 3; EPIC-112 Lotes 2 e 3): o `escalation.json` do
  `ops georef-escalate`.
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
| `disk-lightglue` | ai | `ia-lightglue@1.0.0` | `onnxruntime` | sim | `disk-lightglue-onnx` 1.0.0, `promoted` |
| `loftr` | ai | `ia-loftr@1.0.0` | `onnxruntime` | sim | `loftr-outdoor-onnx` 1.0.0, `provisional` |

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
endereço https de onde veio (num arquivo convertido, como os do LoFTR, o do peso
original). `sha256` é o digest do pack: SHA-256 do JSON canônico dos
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

## O runner DISK + LightGlue (Lote 2)

O contrato do runner (ModelRunner, REQ-AI-005) fica em
`src/ai/dsgeorref_ai/contexts/ai_recovery/domain/runner.py`:

- entra um par de imagens de trabalho em tons de cinza, cada uma com a sua máscara
  (terreno da foto, área válida da referência); saem os pontos casados das duas;
- precisão float32 e device CPU;
- determinismo `BOUNDED_NONDETERMINISTIC`: os mesmos arquivos e threads dão os mesmos pares
  na mesma máquina (o probe confere), e outra máquina pode diferir nos últimos bits;
- orçamento: até `max_keypoints` pontos-chave por imagem (os mais fortes dentro da máscara;
  4096, como no spike #1127) e `threads` threads de CPU (1 por padrão).

O runner só é montado depois que o pack passa nas mesmas verificações do
`modelpack-verify`, e as sessões do ONNX Runtime são criadas a partir dos mesmos bytes cujo
SHA-256 acabou de ser conferido. Os pontos que ele devolve fora das máscaras são
descartados pelo georreferenciamento, seja o que for que o runner faça.

O candidato de homografia feito por um casador de IA é a versão 1.3.0: ele diz qual
casador, qual pack (id, versão e digest), qual runtime e versão, e passa pelo mesmo SGV
que qualquer candidato. Quem decide quando a IA entra é o escalonamento do Lote 3.

## O runner LoFTR (EPIC-112 Lote 1, ADR-074)

Mesmo contrato, outro método: não procura pontos-chave, compara as imagens célula a célula
(8 × 8 px). Diferenças:

- a foto precisa caber em 832 px na resolução de trabalho; maior, o par é recusado com esse
  motivo. A janela de referência pode ser maior: é cortada em ladrilhos;
- `max_keypoints` limita as correspondências, as de maior confiança;
- as contagens de feições são as células dentro de cada máscara.

## `ops modelpack-probe MANIFEST --dir PASTA --registry ARQUIVO [--keypoints N] [--threads N]`

Monta o runner e casa duas vezes uma cena sintética (textura de ruído suavizado, semente
fixa) com ela mesma deformada por uma homografia conhecida. Passa quando:
- as duas execuções dão exatamente os mesmos pares;
- há pelo menos 50 pares;
- os cantos, pela homografia estimada dos pares (MAGSAC, 3 px), caem a até 2 px da
  deformação conhecida.

Saída: 0 passou; 3 pack recusado, modelo ilegível para o runtime ou prova reprovada; 1 ONNX
Runtime ausente ou mais antigo que o manifesto exige, ou arquivo ilegível.

## `ops georef-escalate` (Lote 3): quando a IA entra

```bash
dsgeorref ops georef-run MANIFESTO --profile PERFIL --out classico --root RAIZ
dsgeorref ops georef-verify MANIFESTO --candidates classico --sgv-profile SGV --out vereditos --root RAIZ
dsgeorref ops georef-escalate MANIFESTO --classic classico --verdicts vereditos \
  --profile PERFIL-IA --out ia --root RAIZ \
  --modelpack infra/ai/model-packs/disk-lightglue-onnx-1.0.0.json --pack-dir PASTA-DO-PACK \
  --registry infra/ai/matcher-registry.json [--max-pairs N] [--keypoints N] [--threads N]
dsgeorref ops georef-verify MANIFESTO --candidates ia --sgv-profile SGV --out vereditos-ia --root RAIZ
```

A rodada clássica e os vereditos dela são o ponto de partida (ADR-051, REQ-AIE-002). Cada
par da rodada clássica recebe uma decisão, com o motivo em palavras
(`domain/escalation.py`):

| Motivo | Escala? | Quando |
|---|---|---|
| `classic_failed` | sim | o clássico não fez homografia (o código da falha vai junto) |
| `sgv_rejected` | sim | o SGV rejeitou o candidato clássico (a classe de falha vai junto) |
| `classic_accepted` | não | o SGV aceitou: a IA nunca entra depois de um aceite |
| `classic_reviewable` | não | o SGV mandou para revisão: quem decide é a pessoa |
| `sparse_reviewable` | sim | só com o LoFTR: o SGV mandou o do LightGlue para revisão |
| `classic_problem` | não | o par não rodou no clássico ou não teve veredito utilizável |
| `verdict_missing` | não | o candidato clássico não tem veredito do SGV |

- **O segundo degrau (EPIC-112, ADR-074):** com o pack do LoFTR, o ponto de partida é a
  rodada do DISK + LightGlue e os vereditos dela; `--classic` recebe
  essa pasta e `checkpoint` diz qual foi. A rodada clássica é recusada como ponto de partida
  do LoFTR, e a do LightGlue, como a dele próprio. O perfil é o
  `matching-profile-ia-loftr-0.1.0.example.json`.
- **Orçamento:** os elegíveis rodam na ordem do manifesto, até `--max-pairs` (padrão 100);
  o resto fica `over_budget`, nunca descartado em silêncio.
- **Sem ONNX Runtime ou com o pack recusado:** os elegíveis ficam `unavailable`, com o
  motivo; o resultado clássico não muda.
- **Mesmas janelas e máscaras:** se a rodada clássica usou `--search` ou `--masks`, as
  mesmas pastas são exigidas (conferidas pelo SHA-256 do `run.json`).
- **Os candidatos de IA** vão para `--out`, com um `run.json` cujo runner é o modelo (pack,
  digest e licença; o ONNX Runtime entre as bibliotecas). Um `georef-verify` dessa pasta os
  julga como a qualquer candidato: o SGV nunca lê qual casador fez o candidato.
- Saída: 0 quando todo par elegível rodou com a IA (ou nenhum era elegível); 3 quando algum
  elegível não rodou (orçamento, IA indisponível ou problema no par), e os outros seguiram;
  1 para entrada inutilizável.
