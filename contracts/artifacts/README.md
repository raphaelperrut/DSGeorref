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

`dsgeorref ops artifactset-verify PASTA` verifica um set sem confiar em quem o escreveu:
- o manifesto contra o contrato, o registry e os perfis;
- o root digest;
- os caminhos dentro da pasta, sem links simbólicos;
- tamanho e SHA-256 de cada arquivo;
- arquivos sem descritor;
- os metadados geoespaciais declarados contra uma leitura independente do raster.

Cada problema vem com o código da SPEC-005 §40. Saída 0 íntegro, 3 quebrado, 1
inutilizável.
