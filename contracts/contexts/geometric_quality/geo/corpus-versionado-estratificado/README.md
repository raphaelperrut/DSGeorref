# Corpus científico versionado e estratificado (BC-007, EPIC-021)

Contrato do manifesto de corpus usado para avaliar e promover o georreferenciamento
(REQ-EPIC-021, REQ-FS1-010, REQ-SCP-001, ADR-053).

- `corpus-manifest.schema.json`: forma do manifesto, versão `1.0.0`.
- `examples/corpus-manifest.example.json`: manifesto sintético. Os hashes não correspondem a arquivos reais.
- As invariantes que o schema não expressa ficam em
  `src/geo/dsgeorref_geo/contexts/geometric_quality/domain/corpus/`:
  - as referências cruzadas resolvem;
  - todo positivo tem gabarito do próprio par;
  - negativo é `easy` ou `hard` e nunca tem gabarito;
  - estratos usam só os valores declarados;
  - a partição não tem vazamento.

## Regras

- **Dados fora do repositório.** Imagens e pontos de controle ficam sob a pasta indicada por
  `storage.root_env`, com caminhos relativos. O repositório guarda só o manifesto, com SHA-256 e tamanho de cada arquivo.
- **Década é dado.** O estrato `decade` é obrigatório, e nenhuma década fica fixa no código.
- **Partição sem vazamento.** Todos os alvos de um `leakage_group` (faixa de voo, área) ficam na
  mesma partição: `development`, `validation_protected` ou `holdout_blind`. Uma partição já vista
  declara `contamination`.
- **Direitos explícitos.** Cada fonte declara:
  - `custodian`: quem guarda e fornece o acervo, sem implicar titularidade;
  - licença: SPDX, ou `NOASSERTION` quando não há licença formal;
  - titular, ou `UNDECLARED`;
  - base de acesso;
  - restrições conhecidas;
  - atribuição (ADR-056).
- **Versão do corpus.** É o SHA-256 do JSON canônico (chaves ordenadas, sem espaços, ASCII).
  Mudar qualquer campo muda a versão.
