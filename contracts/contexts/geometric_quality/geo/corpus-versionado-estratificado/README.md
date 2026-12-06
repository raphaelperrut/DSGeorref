# Corpus científico versionado e estratificado (BC-007, EPIC-021)

Contrato do manifesto de corpus usado para avaliar e promover o georreferenciamento
(REQ-EPIC-021, REQ-FS1-010, REQ-SCP-001, ADR-053).

- `corpus-manifest.schema.json`: forma do manifesto, versão `1.0.0`.
- `examples/corpus-manifest.example.json`: manifesto sintético. Os hashes não correspondem a arquivos reais.
- `gcp-set.schema.json`: gabarito de um par positivo, versão `1.0.0` (Lote 2). Os pontos do alvo ficam em pixels da imagem original; os da referência ficam em metros no CRS de mapa declarado (leste, norte), e não no recorte usado para marcar. Exemplo em `examples/gcp-set.example.json`.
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

## Ferramentas (Lote 2)

- `dsgeorref ops corpus-verify MANIFESTO [--root PASTA]` confere cada arquivo do corpus
  (existência, tamanho e SHA-256) sob a raiz, que vem de `--root` ou da variável de
  `storage.root_env`. Também confere cada gabarito: se é válido e se bate com o manifesto
  (ids, hashes de alvo e referência, número de pontos). Saída 0 ok, 3 problemas, 1 manifesto
  ou raiz inutilizáveis. Caminhos que saem da raiz são recusados.
- `dsgeorref ops corpus-report MANIFESTO` mostra o relatório de estratificação.
- `adapters/corpus/marking.py` converte a saída da página de marcação do spike #1127
  (`marcacoes.json` + `pares.json`) em arquivos `gcp-set`.
