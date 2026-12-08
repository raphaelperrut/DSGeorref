# Máscara analítica (BC-006, EPIC-045)

Para cada pixel da foto, **o que a análise pode usar**. A máscara nunca muda a foto nem a
saída: o COG (EPIC-044) mostra a foto inteira, margens incluídas. Ela só diz ao casamento
de pontos (e, no EPIC-050, ao SGV) onde há terreno.

- `mask-profile.schema.json` 1.1.0: o perfil (MaskProfile). A 1.1.0 (Lote 2) acrescenta a
  seção `metadata`; perfis 1.0.0 não são mais aceitos.
- `analysis-mask.schema.json` 1.0.0: a máscara de uma foto.
- Exemplos em `examples/`. `analysis-mask.example.json` é exatamente o que
  `ops mask-build` grava para a varredura sintética de
  `tests/geo/georeferencing/masking/conftest.py` com o perfil de exemplo.
- Domínio: `src/geo/dsgeorref_geo/contexts/georeferencing/domain/masking/`.

## Classes

| Valor | Classe | O que é |
|---|---|---|
| 0 | `terrain` | a área de análise |
| 1 | `empty_border` | moldura, borda do filme, fundo do scanner |
| 2 | `marginal_metadata` | marcas fiduciais, faixas de voo, datas, legendas |

## Como a máscara é encontrada (Lote 1, REQ-MSK-001)

Pelos tons da própria foto, nunca por uma faixa fixa:
1. A foto é reduzida até o maior lado ter `analysis_px`, em cinza de 8 bits (média das
   três primeiras bandas, na escala do tipo de dado, sem esticar o contraste), e passa
   por um filtro de mediana (`smoothing_px`).
2. **O centro da foto diz como é o terreno** (`core_ratio`): os quantis escuro e claro
   dos tons dele. Os limites são `dark_ratio` × quantil escuro e
   255 − `light_ratio` × (255 − quantil claro).
3. **Vazio é todo tom além dos limites**: quase preto (1, 2, 3, não só 0) ou quase branco
   (252, não só 255), dentro da faixa de `max_border_ratio` a partir das bordas.
4. **A borda é a região vazia que chega à beira da foto**, crescida por `safety_px` para
   cobrir a transição borrada entre moldura e terreno. Uma sombra escura no meio da foto
   não toca a beira e continua terreno. Um lago escuro na beira nunca vira moldura além
   de `max_border_ratio`.
5. **Terreno é a maior região que sobra.** O que mais sobra está cercado pela borda
   (marcas fiduciais, legendas) e é metadado marginal: fora da análise, mas nunca da
   saída.
6. As classes voltam ao tamanho da foto (vizinho mais próximo) e vão para
   `analysis-mask.tif` (uma banda de 8 bits, DEFLATE, espaço de pixel da foto, sem
   georreferência).

## Metadados marginais (Lote 2, REQ-MSK-002)

Fora do terreno, a borda não é toda vazia: marcas fiduciais, faixas de voo, datas e
legendas ficam na moldura e na borda do filme. **Marca é o que se destaca do próprio
fundo, não um tom**: cruz branca na moldura preta e data preta na borda branca do filme
são marcas; a moldura (1 a 3) e a borda do filme (252 a 254) são fundo, por mais escuras
ou claras que sejam. No cinza da escala de análise, antes de qualquer suavização (a
mediana apagaria um traço fino):
1. o fundo de cada pixel é a mediana da janela `background_px` em volta (a mediana
   mantém no lugar o degrau reto entre moldura e borda do filme);
2. candidato é o pixel que se afasta do fundo mais de `contrast` níveis, fora do terreno
   e a mais de `terrain_guard_px` dele (a transição borrada não é marca);
3. grupos com menos de `min_area_px` pixels são poeira; o resto cresce `grow_px` para
   cobrir o traço inteiro, nunca para dentro do terreno.

As regiões cercadas pela borda (Lote 1) continuam metadado. O algoritmo passa a
`borda-por-tons` 1.1.0. Metadado nunca é terreno nem vazio, e a foto e a saída continuam
com ele.

O documento `analysis-mask.json` registra:
- a foto (SHA-256 e tamanho), o perfil e o algoritmo (`borda-por-tons` 1.1.0);
- os limites de tom medidos;
- a profundidade mediana da borda em cada lado, em pixels da foto (uma foto
  digitalizada levemente torta tem a moldura mais grossa numa ponta);
- a fração de cada classe e o raster de classes pelo SHA-256;
- `parent_sha256` e `corrections`, para as correções do operador (Lote 3).

Com menos de `min_terrain_ratio` de terreno, a máscara é recusada e nunca usada.

## Comando

```bash
dsgeorref ops mask-build FOTO.tif --mask-profile PERFIL.json --out PASTA [--sha256 SHA]
```

A foto é aberta só para leitura, e o SHA-256 é conferido antes e depois (com `--sha256`,
contra o registrado). Uma máscara que já existe na pasta nunca é sobrescrita. Saída 0
gravado; 3 recusado (pouco terreno, foto diferente, máscara existente); 1 entrada
inutilizável.

### Corpus e casamento (Lote 2)

```bash
dsgeorref ops georef-masks MANIFESTO --mask-profile PERFIL.json --out PASTA [--root DIR] [--pair ID ...]
dsgeorref ops georef-run MANIFESTO --profile PERFIL.json --out SAIDA --masks PASTA [...]
```

`georef-masks` gera a máscara de cada alvo dos pares escolhidos (uma vez por alvo) em
`PASTA/<asset id do alvo>/`, conferindo a foto contra o SHA-256 do manifesto, e grava
`PASTA/masks.json`, ligado ao digest do corpus e ao perfil. Máscara já existente para a
mesma foto e o mesmo perfil é reaproveitada; para outra foto ou outro perfil é problema,
nunca sobrescrita. Uma foto com problema nunca para as outras: saída 0 todas com máscara;
3 alguma separada; 1 entrada inutilizável.

Com `georef-run --masks`, as features de cada alvo vêm só do terreno da sua máscara, no
lugar da faixa fixa `target_border_ratio` do perfil de casamento. A máscara tem de ser da
foto (SHA-256 e tamanho) e o raster tem de ser o que o documento nomeia. Cada linha do
`run.json` nomeia a máscara pelo SHA-256, o passo do executor vira `target_analysis_mask`
e a proveniência (`georef-provenance`) ganha a entrada `analysis_mask`. Alvo sem máscara
utilizável é problema só daquele par, nunca volta em silêncio para a faixa fixa.
