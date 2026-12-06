# Corpus v1 — AST-10 / MI 1991 (EPIC-021, #277)

Primeiro corpus real do benchmark geométrico (ADR-053). Aqui ficam só o manifesto, os
hashes e os relatórios; **nenhuma imagem e nenhum ponto marcado entram no repositório**.
Os arquivos vivem fora dele, na raiz apontada por `DSGEOREF_CORPUS_ROOT` (no computador
do Owner, `E:\AST10`).

| Item | Valor |
|---|---|
| `corpus_id` / versão | `ast10-mi1991` / `1.0.0` |
| `corpus_digest` | `8fca2cb9da7182deea78796dbf383b91ae419daa77efd4636a5e173b3053894e` |
| Alvos | 33 fotos AST-10 (USAF, década de 1960, ~1:60.000, 600 dpi, GSD ≈ 2,54 m), folha MI 1991 |
| Referência | CBERS-4A WPM pancromática, 2 m, 2025-07-12, EPSG:32723 (1 arquivo, 1,6 GB) |
| Gabaritos | 33 `gcp-set` 1.0.0, 759 pontos homólogos marcados pelo Owner no spike #1127 |
| Pares | 33 positivos, 8 negativos fáceis, 7 negativos difíceis |

## Partição (por faixa de voo)

| Partição | Faixas | Positivos | Negativos (fácil/difícil) |
|---|---|---|---|
| development | 4805a (037xx), 4755a (84xx) | 15 | 4 / 3 |
| validation_protected | 4750b (117xx) | 8 | 2 / 2 |
| holdout_blind | 4800c (81xx) | 10 | 2 / 2 |

O `leakage_group` é a faixa: fotos vizinhas da mesma faixa se sobrepõem e nunca ficam em
partições diferentes. **Contaminação declarada:** todas as fotos foram usadas no spike
#1127, então a validação e o holdout desta versão não são cegos. Um holdout cego exige
fotos novas (versão futura do corpus).

## Janelas de referência

Cada par tem `reference_window` (EPSG:32723), o recorte de ~22 km da referência usado no
casamento. Os negativos usam a mesma referência dos positivos, mas olhando para outro
lugar; a invariante do domínio garante que a janela de um negativo não toca a do
positivo do mesmo alvo.

- **Fáceis:** a janela do positivo de outra foto, a 24–52 km.
- **Difíceis:** a janela do próprio positivo deslocada 24 km (mesma paisagem, mesmo
  relevo), sem nenhum ponto do gabarito dentro.

## Estratos e lacunas

`decade` ∈ {1960, 2020} e `reference_coverage` ∈ {completa, parcial} (parcial quando a
referência cobre menos de 95% da janela do spike). O relatório aponta a lacuna
`decade=2020` nos alvos: não há fotos recentes como alvo nesta versão.

## Direitos

- **AST-10:** acervo sob custódia de órgãos públicos brasileiros, de acesso à população.
  Sem licença formal conhecida (`NOASSERTION`), titularidade não afirmada (`UNDECLARED`),
  nenhuma restrição conhecida. Falamos em posse/custódia, não em propriedade.
- **CBERS-4A:** distribuição gratuita do INPE (`NOASSERTION`, titular INPE).

## Como verificar

```bash
export DSGEOREF_CORPUS_ROOT=/caminho/para/AST10
dsgeorref corpus-verify infra/benchmarks/corpora/ast10-mi1991/corpus-manifest.json
dsgeorref corpus-report infra/benchmarks/corpora/ast10-mi1991/corpus-manifest.json
```

`relatorio-verificacao.json` é a saída do `corpus-verify` (código 0) rodado em
2026-12-05 sobre os arquivos do Owner: 34 ativos e 33 gabaritos conferidos por tamanho e
SHA-256. `relatorio-corpus.json` é a saída do `corpus-report`.

Observação: na pasta montada pela ponte remota, duas execuções acusaram SHA-256
divergente em arquivos diferentes a cada vez (8449/8450 e depois a referência), enquanto
`sha256sum` dava sempre o hash declarado. A terceira execução passou limpa. Foi leitura
instável da montagem, não alteração dos arquivos; vale repetir a verificação antes de
concluir que um arquivo mudou.
