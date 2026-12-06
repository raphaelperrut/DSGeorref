# Busca provável de referências (BC-005, EPIC-022)

Contratos da primeira versão da busca: para cada foto, a partir de uma informação prévia
de localização, janelas de referência ranqueadas num catálogo **local** (ADR-047). Fontes
remotas, aquisição e expansão entre provedores são dos EPIC-027, 058, 059 e 060.

- `search-request.schema.json` 1.0.0: alvos (SHA-256, tamanho, GSD aproximado) com a
  informação prévia de cada um, e as referências locais (CRS, extensão, GSD, usos:
  `localization` para o casamento grosso, `matching` para receber janelas).
- `search-profile.schema.json` 1.1.0 (o Lote 2 acrescentou `max_scale_ratio`): todos os parâmetros, com hash. A localização grossa
  embute um `matching-profile` do BC-006 no GSD grosso. Janela, grade e orçamento ficam
  aqui, nunca no código. O exemplo é provisório.
- `reference-candidate-set.schema.json` 1.1.0 (o Lote 2 acrescentou `localization_note`): por alvo, janelas ranqueadas com score em
  [0, 1], origem e explicação; recusa com código; orçamento gasto e `truncated`.

## Informação prévia

| Forma | Como vira área |
|---|---|
| `sheet` INOM (ex.: `SD-23-V-C-I`) | cálculo exato da nomenclatura, até 1:25.000, em SIRGAS 2000 |
| `sheet` MI (ex.: `1991`) | tabela MI → INOM versionada (CSV `mi,inom`), depois o cálculo |
| `bbox` | o retângulo, convertido para o CRS de cada referência com bordas densificadas |
| `point` | centro e raio de incerteza em metros |
| `unknown` | aceito no contrato e **recusado** com `unknown_prior_unsupported` até existir a triagem nacional (mosaico relativo, BC-008; ver #278) |

## Regras

- **Só ranqueia.** Nenhum candidato traz GCP, homografia final ou aceite: a posição vem do
  BC-006 e do SGV (REQ-AI-010 vale igual para a IA de retrieval).
- **Janela:** quadrada, com lado igual à pegada estimada do alvo (tamanho × GSD) vezes
  `footprint_factor`, nunca menor que `min_size_m`. Em volta de um ponto, cresce duas vezes
  a incerteza. Sobre uma área, uma grade cobre a área acrescida de meia janela de cada lado (a foto de borda tem o centro fora da folha) com `overlap_ratio`, da janela mais
  central para fora; a explicação diz a posição de cada uma.
- **Orçamento explícito:** acima de `max_windows_per_target`, o resultado sai com
  `truncated: true`, nunca cortado em silêncio.
- **Recusas com código:** `unknown_prior_unsupported`, `sheet_not_found`,
  `invalid_prior` e `no_reference_overlap`.

O código fica em `src/geo/dsgeorref_geo/contexts/reference_discovery/`.

## Localização grossa (Lote 2)

Com os arquivos à mão, cada alvo é casado inteiro, reduzido ao GSD grosso do
`matching-profile` embutido (32 m no exemplo, provisório), com cada referência de
`localization` lida sobre a área prévia (mais meia janela de margem, porque a foto pode
passar da borda da folha). Usa as funções publicadas do BC-006 (MatchSet, USAC_MAGSAC e
composição), com os mesmos códigos de falha.

A localização só vale quando, ao mesmo tempo:
- a estimação deu certo com pelo menos `min_inliers` inliers;
- a escala linear da pegada projetada fica entre 1/`max_scale_ratio` e `max_scale_ratio`
  da pegada estimada;
- o centro projetado cai dentro da área lida.

A incerteza é o limiar do estimador em metros (limiar em px × GSD grosso). A janela grossa
vai à frente da grade, com score inliers / (inliers + mínimo), e `localization_note` diz
por que a localização foi usada ou descartada. Ela só ranqueia: a posição final vem do
casamento fino e do SGV. A folha reduzida fica em cache no processo, porque serve ao lote
inteiro.

## Rodar sobre um corpus (Lote 3)

```bash
dsgeorref ops georef-search MANIFESTO --profile PERFIL_DE_BUSCA --out BUSCA \
  --sheet MI:1991 [--root RAIZ] [--pair ID ...]
dsgeorref ops georef-run MANIFESTO --profile PERFIL_DE_MATCHING --out SAIDA \
  --search BUSCA [--root RAIZ] [--pair ID ...]
```

- O `georef-search` monta o `search-request` a partir dos pares escolhidos. Os alvos levam
  o tamanho lido do cabeçalho do arquivo e o GSD do manifesto. As referências levam o CRS e
  a extensão lidos do arquivo, com os dois usos. Todos os alvos recebem a mesma folha
  (`MI:<número>` pela tabela nacional, ou `INOM:<código>`).
- O comando confere o SHA-256 de cada arquivo e grava `request.json`, `candidates.json` e
  `search.json`, o resumo amarrado ao digest do corpus.
- Saída 0: todo alvo teve resultado (recusa codificada é resultado). Saída 3: arquivo
  ausente ou alterado. Saída 1: entrada inutilizável.
- Com `--search`, o `georef-run` usa, para cada par, a primeira janela que a busca
  ranqueou para aquele alvo naquela referência, no lugar da `reference_window` do
  manifesto. Cada linha do `run.json` diz de onde veio a janela (origem, posição, score).
  Alvo sem janela é problema, nunca volta em silêncio para a janela do manifesto.
