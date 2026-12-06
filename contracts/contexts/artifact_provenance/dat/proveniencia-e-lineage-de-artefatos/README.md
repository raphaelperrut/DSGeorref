# Proveniência e lineage de artefatos (BC-013, EPIC-026)

`provenance.schema.json` **1.0.0** é o `PROVENANCE_MANIFEST` do SPEC-005 (§21, e o tipo de
mesmo nome em `contracts/artifacts/artifact-kind-registry.yaml`). Ele descreve como um
conjunto de artefatos foi produzido (REQ-ART-001, REQ-AI-005) e complementa o
`ArtifactSetManifest` v2 (`contracts/artifacts/`): o manifesto do set traz identidade,
descritores, publicação e uma lineage enxuta, e este documento traz a granularidade
científica (papéis das entradas, executor, perfis, resultado). Ligar os dois na publicação
atômica é o EPIC-046. Inspirado no W3C PROV, sem o PROV-JSON completo:

| Bloco | O que diz |
|---|---|
| `artifact_set` | id, projeto, classe de retenção (`project` ou `pinned`, as do catálogo do EPIC-012) e os itens: nome relativo, tipo de mídia, SHA-256 |
| `inputs` | cada entrada com papel (`target`, `reference`...), nome, SHA-256 e origem: `asset` do projeto, outro `artifact_set` ou fonte `external` |
| `activity` | a operação, início e fim (com fuso), o **manifesto do executor** e o job e a tentativa, quando houver |
| `policies` | perfis e plano que governaram a atividade, por id, versão e SHA-256; um de cada tipo |
| `outcome` | `succeeded` ou `failed` e, quando o SGV julgou o resultado, o veredito, a classe de falha (só e sempre num rejeitado) e o SHA-256 da evidência |

O **manifesto do executor** (REQ-AI-005) é o mesmo para o pipeline clássico e para
modelos:
- `runner_id`, `runner_version` e `kind` (`classic` ou `model`);
- `model`, só para modelos: nome, versão, SHA-256 dos pesos e licença;
- `device` (`cpu`, `cuda`, `rocm` ou `mps`, com nome opcional) e `precision`;
- `preprocessing`, as etapas em ordem com os parâmetros efetivos;
- `seed`;
- `libraries`, com nome e versão.

O dispositivo e as bibliotecas cobrem a "classe de ambiente" que o SPEC-005 pede.

O documento é imutável e identificado pelo SHA-256 do JSON canônico. O leitor do domínio
(`dsgeorref.contexts.artifact_provenance.domain.provenance`) é fail-closed e confere
também o que o schema não alcança:
- nomes de itens únicos;
- nenhum item é entrada da própria atividade;
- a atividade não termina antes de começar, e as datas têm fuso;
- uma política de cada tipo;
- a semente é inteira, não booleana.

## Lineage entre documentos (Lote 2)

```bash
dsgeorref ops provenance-check PASTA --assets ASSETS.json
```

Lê cada `*.json` da pasta como um documento de proveniência e os assets conhecidos do
projeto (`assets.schema.json` 1.0.0: id, projeto e SHA-256). Recusa:
- um conjunto descrito mais de uma vez;
- uma entrada `asset` desconhecida, de outro projeto ou com outro SHA-256. Sem
  `--assets`, toda entrada de asset vira problema: nada é aceito na confiança;
- uma entrada `artifact_set` que não está descrita na pasta, que é de outro projeto, que
  falhou ou que não produziu um item com aquele SHA-256;
- um ciclo, nomeado pelo caminho que o fecha (a lineage é um DAG, SPEC-005 §32);
- um conjunto `pinned` derivado de outro que não é `pinned`, porque a retenção apagaria
  um pai que o filho precisa continuar explicando.

Entradas `external` ficam registradas pelo SHA-256 e não são seguidas. A saída traz, por
conjunto, os conjuntos pais, os assets e as fontes externas. Saída 0 quando a lineage é
consistente, 3 quando algum documento é ilegível ou a lineage está quebrada, 1 quando a
pasta ou o arquivo de assets são inutilizáveis. É código puro do BC-013: não precisa do
stack geo, de configuração, de banco nem de token.

Exemplos:
- `examples/provenance.example.json`: georreferenciamento clássico de uma foto do AST-10,
  com veredito do SGV. Os hashes são ilustrativos.
- `examples/provenance-model.example.json`: um executor de modelo em CUDA/fp16, com job e
  tentativa.
