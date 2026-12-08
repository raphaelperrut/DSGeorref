# Resultados por imagem (BC-012, EPIC-030 Lote 3)

**Toda imagem do lote tem um resultado consultável, seja sucesso ou falha**
(REQ-EPIC-037). O resultado traz o nome, o diretório e o caminho relativos, o status, o
diagnóstico da falha e a lineage.

- `image-result.schema.json` 1.1.0: o resultado de uma imagem (ImageResult).
- `image-results.schema.json` 1.1.0: o arquivo `results.json` exportado.
- **1.1.0 (EPIC-044 Lote 3):** a lineage ganha `render_provenance_sha256`, o SHA-256 da
  proveniência da renderização que fez os COGs da imagem. Só imagem aceita é renderizada,
  então só ela pode ter esse valor; `null` quando ainda não foi renderizada.
- Exemplos em `examples/`: a exportação de uma rodada de teste com sete imagens (uma
  delas à parte), em JSON e CSV, e o resultado rejeitado dela. O teste
  `tests/backend/result_reporting/results/` confere que os exemplos são exatamente o que
  o comando exporta.
- Domínio: `src/backend/dsgeorref/contexts/result_reporting/domain/results/`.

## Um resultado

| Campo | O que é |
|---|---|
| `image` | id, nome, diretório e caminho relativos à raiz do lote, e o SHA-256 registrado |
| `attempt` | a tentativa que produziu o resultado (o par do corpus) |
| `status` | `accepted`, `reviewable`, `rejected`, `failed` ou `cancelled` |
| `diagnostic` | o FailureDiagnostic 2.0.0 da falha (Lote 2), ou `null` |
| `lineage` | SHA-256 canônico do candidato de homografia, do documento de proveniência e, se houver, da proveniência da renderização |

O diretório de uma imagem na raiz do lote é `""`. Um caminho absoluto, com `..`, `.`,
`\`, letra de unidade ou segmento vazio é recusado.

## Status e invariantes

| Status | Quando | Diagnóstico | Lineage |
|---|---|---|---|
| `accepted` | o SGV aceitou a homografia | nenhum | candidato e proveniência |
| `reviewable` | o SGV pediu revisão (revisão não é falha) | nenhum | candidato e proveniência |
| `rejected` | o SGV rejeitou a homografia | da verificação | candidato e proveniência |
| `failed` | a imagem não foi georreferenciada | de outra etapa (entrada, matching, execução...) | o que houver |
| `cancelled` | a imagem não foi processada | nenhum | nenhuma |

- **Arquivo ausente ou alterado desde o registro → `failed` com `input.unavailable`**,
  antes de qualquer outra coisa: nada calculado a partir de outro arquivo é resultado
  desta imagem. A lineage fica vazia.
- Um candidato que falhou (sem homografia) é `failed` com o diagnóstico do matching. O
  veredito do SGV para ele é `no_candidate`, e os dois precisam concordar.
- O domínio confere um resultado gravado: o nome e o diretório saem do caminho, e o
  diagnóstico é conferido contra a versão da taxonomia que ele declara.
- `cancelled` existe para as execuções por job. O comando de arquivos abaixo não o produz,
  porque só reporta as imagens que a rodada tomou.

## Exportação: `dsgeorref ops georef-results`

```bash
dsgeorref ops georef-results MANIFESTO --candidates CANDIDATOS --verdicts VEREDITOS \
  --provenance PROVENIENCIA/provenance --out SAIDA [--root RAIZ] [--renders COGS]
```

Lê o que `georef-run`, `georef-verify` e `georef-provenance` deixaram e grava
`SAIDA/results.json` e `SAIDA/results.csv`:
- **as imagens** são os alvos dos pares positivos da rodada. Os pares negativos são
  controles do benchmark, não imagens do lote, e só entram na contagem
  `controls_not_reported`;
- **cada arquivo de imagem é conferido** sob a raiz do corpus (`--root` ou a variável que o
  manifesto indica). Um caminho que sai da raiz é recusado;
- **tudo amarrado por SHA-256**: a rodada e os vereditos são deste manifesto e do mesmo
  perfil de matching; o veredito é deste candidato; a proveniência cita estes arquivos de
  candidato e veredito e esta imagem.

**Imagem à parte (`unreported`).** Às vezes não dá para montar o resultado de uma
imagem: a rodada registrou um problema que não tem código na taxonomia (por exemplo,
nenhuma janela da busca para o alvo), ou um documento da tentativa falta ou não bate
(candidato, veredito ou proveniência de outra coisa). Essa imagem não ganha um status
inventado: ela vai para a lista `unreported` de `results.json`, com a imagem, a tentativa
e o problema em palavras, e entra na contagem `summary.unreported`. **O resto do lote é
exportado normalmente**: uma imagem com problema nunca segura as outras. Cada imagem
aparece uma vez só, em `results` ou em `unreported`.

O CSV tem uma linha por imagem das duas listas, em ordem de caminho relativo, com as
colunas `image_id`, `name`, `directory`, `relative_path`, `image_sha256`, `status`,
`attempt`, `code`, `stage`, `category`, `retryability`, `remediations` (separadas por `;`),
`summary`, `candidate_sha256`, `provenance_sha256`, `render_provenance_sha256` e `problem`. Uma imagem à parte tem o
status `unreported` e o problema na coluna `problem`. Uma célula que uma planilha leria
como fórmula (começa com `=`, `+`, `-`, `@`, tab ou retorno de carro) é gravada com um `'`
na frente, então abrir o arquivo nunca executa nada.

**Códigos de saída:**
- 0: gravado, todas as imagens reportadas;
- 3: gravado, mas alguma imagem ficou à parte. O relatório impresso lista cada uma com o
  problema (`problems`), e `results.json` e `results.csv` trazem todas;
- 1: entrada inutilizável (manifesto, rodada ou vereditos de outro corpus, raiz do
  corpus indisponível, caminho fora da raiz). Nada é gravado.

O comando é código puro do BC-012: não precisa da pilha geo, de configuração, de banco
nem de token.

## Demonstração AST-10

`infra/benchmarks/corpora/ast10-mi1991/benchmark-epic-030-resultados.json` mostra o
resultado de cada uma das 15 fotos da partição `development`, montado só com dados que
já estão no repositório. Veja o README do corpus.
