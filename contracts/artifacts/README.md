# Artifact Contract

Contratos executáveis de `SPEC-005`. O registry de kinds define os tipos admitidos; o descriptor descreve cada arquivo; o ArtifactSet manifest agrega e registra lineage; publication record prova a promoção atômica. A v1 do manifest foi preservada em `compatibility/` somente para leitura durante a janela declarada.

## Runtime e verificação (EPIC-046)

- `artifact-kind-registry.json` é a forma que o runtime lê do registry. A autoridade
  continua sendo o `artifact-kind-registry.yaml`, e um teste mantém os dois idênticos,
  assim o produto não precisa de parser YAML.
- `profiles/AVP-*.json` são os perfis de validação versionados
  (`artifact-validation-profile.schema.json`), um por `default_profile` do registry
  usado hoje: COG, GeoTIFF intermediário, máscara, JSON, relatório, manifesto de
  proveniência e preview. Um kind cujo perfil ainda não existe é recusado
  (`ARTIFACT_KIND_UNKNOWN`): nada passa sem perfil.
- O **root digest** é o SHA-256 do manifesto em JSON canônico (chaves ordenadas, sem
  espaços, UTF-8, sem NaN), com o próprio `root_digest` zerado (64 zeros) e os
  descritores ordenados por `artifact_id`.
- O bundle é uma pasta com `manifest.json` na raiz e cada artifact no seu caminho
  relativo. O `publication-record.json` (Lote 2) é o único outro arquivo do bundle; os
  dois nomes são reservados na raiz.
- `shape` é [linhas, colunas] (com as bandas na frente quando há mais de uma). `bbox` é
  [x mín, y mín, x máx, y máx] das bordas dos pixels. Uma máscara no espaço da foto
  declara `crs: null`.

- Registry 1.1.0 (EPIC-048 Lote 3): kind `MARGINAL_METADATA` (metadados marginais de uma
  foto, `application/json`), perfil `AVP-METADATA-1`, que lê o arquivo pelo contrato
  `marginal-metadata/1.0.0` (o leitor vem do BC-006 por porta). É um set de apoio: não
  passa pelo portão do SGV, porque nada nele muda o georreferenciamento.

`dsgeorref ops artifactset-verify PASTA` verifica um set sem confiar em quem o escreveu:
- o manifesto contra o contrato, o registry e os perfis;
- o root digest;
- os caminhos dentro da pasta, sem links simbólicos;
- tamanho e SHA-256 de cada arquivo;
- arquivos sem descritor;
- os metadados geoespaciais declarados contra uma leitura independente do raster.

Cada problema vem com o código da SPEC-005 §40. Saída 0 íntegro, 3 quebrado, 1
inutilizável.

## Publicação atômica (EPIC-046 Lote 2)

`dsgeorref ops artifactset-publish ORIGEM --request PEDIDO.json --root RAIZ` publica um
set a partir de um pedido (`artifact-publication-request.schema.json` 1.0.0). Ids,
tamanhos, SHA-256, datas e digests são do publicador, nunca do pedido. Sob um lock, em
`RAIZ/.staging/<id>` (no mesmo filesystem):
1. copia e faz fsync de cada arquivo, depois dos diretórios;
2. monta os descritores; metadados geoespaciais não declarados são lidos do arquivo;
3. roda todos os validadores do perfil de cada kind. HARD barra, SOFT vira aviso. O
   COG é checado pelo layout lido dos bytes, e os metadados declarados são relidos do
   arquivo (round-trip, REQ-RAS-005);
4. passa pelo **portão do SGV**: um set cujo PRIMARY é COG ou GeoTIFF só publica com o
   relatório do SGV, lido pelo leitor do próprio SGV, `accepted` ou `reviewable`, de um
   candidato que o PRIMARY nomeia no lineage;
5. sela o manifesto, verifica o staging como um leitor faria e grava o
   `publication-record.json`;
6. faz **um** rename para `RAIZ/<artifact_set_id>`, fsync da raiz e deixa tudo somente
   leitura.

Um erro antes do rename leva o staging inteiro para `RAIZ/.failed/<id>`, com registro
FAILED e o código do erro. Uma queda do processo deixa o staging sem lock, e
`ops artifactset-recover RAIZ` o manda para `.failed`. Um set renomeado e ainda gravável
é verificado e fica somente leitura (reconciliado), ou é relatado como corrompido sem
ser tocado. Nada é apagado.

Para o validador `json.schema`, o perfil ou `properties.schema` nomeia o contrato
(`sgv-verdict/2.0.0`, `provenance/1.0.0`), lido pelo leitor do contexto dono. Sem leitor,
o validador é HARD.

## Quem publica o quê (EPIC-046 Lote 3)

Os produtores do BC-006 não publicam sozinhos: cada um deixa um
`publication-request.json` ao lado do que fez, e `ops artifactset-publish` faz o resto.

- **`georef-render`**: COG técnico PRIMARY, COG de entrega, máscaras de validade,
  grade, relatório, o veredito do SGV (`sgv-verdict.json`) e a proveniência. É um set de
  **resultado**: passa pelo portão do SGV, que lê o veredito do próprio candidato.
- **`georef-render-demo`**: os mesmos arquivos, sem PRIMARY (os COGs entram como
  EVIDENCE). É um set de **apoio** e nunca vira resultado.
- **`mask-build`** e **`mask-correct`**: a máscara é PRIMARY, com as classes declaradas, e
  o documento entra como relatório. A versão corrigida tem entre as entradas a versão que
  corrige e cada arquivo de correção.

As entradas têm ids derivados do SHA-256
(`uuid5(URL, "dsgeorref:sha256:<sha>")`), e o projeto é `corpus:<corpus_id>` ou
`photo:<sha>`. A mesma entrada é sempre o mesmo id.
