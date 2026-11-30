# ADR-061 — Assinatura dos bundles do scheduler

- **Status:** `Accepted`
- **Baseline:** `EPIC-104 Lote 4 (#234)`
- **Aprovador:** `Project Owner`
- **Owner normativo:** `ADR-061`
- **Boundary independente:** `SIM`
- **Decisões em aberto:** `Nenhuma`
- **Bounded Contexts:** `BC-010` — Orquestração de Jobs e Recursos

## Contexto

O bundle do scheduler (REQ-SRP-004) sai da instância e precisa ser assinado. O produto não tinha
chave de assinatura em runtime. O Owner já tem uma chave Ed25519 e decidiu (30/11, #234) usá-la,
sem criar outra.

## Decisão

- Os bundles do scheduler (`scheduler-bundle/1`) são assinados com Ed25519 sobre o JSON canônico do
  bundle sem o campo `signature` (chaves ordenadas, sem espaços, ASCII). O bundle traz também o
  SHA-256 do mesmo JSON sem `integrity` e `signature`.
- **Quem guarda a chave:** o Owner. A chave privada fica fora do repositório e do banco; a
  instalação lê o arquivo do caminho em `DSGEOREF_BUNDLE_SIGNING_KEY` (PEM PKCS#8 ou formato
  OpenSSH), com passphrase opcional em `DSGEOREF_BUNDLE_SIGNING_PASSPHRASE`. Sem chave configurada,
  nenhum bundle é emitido (fail-closed).
- **Como verificar:** com a chave pública (PEM ou a linha `ssh-ed25519` do OpenSSH),
  `dsgeorref ops replay ARQ --public-key ARQ` confere o SHA-256 e a assinatura antes de refazer as
  decisões. O bundle nomeia a chave por `keyId`, o SHA-256 da chave pública bruta.
- **Como rotacionar:** trocar o arquivo apontado pela variável; bundles novos passam a ter o novo
  `keyId`. Bundles antigos continuam verificáveis com a chave pública antiga, que o Owner guarda.
- **Escopo da chave:** por decisão do Owner, a mesma chave pode assinar outros artefatos (commits,
  releases). Um bundle assinado não se distingue, só pela assinatura, de outro artefato assinado
  pela mesma chave; o `schema` do documento assinado é o que diz que é um bundle do scheduler. Risco
  aceito pelo Owner.

## Invariantes

- a chave privada nunca é gravada no repositório, no banco, em logs nem no bundle;
- nenhum bundle sai sem assinatura;
- detalhes locais e reversíveis pertencem a issues, contratos ou código.

## Alternativas consideradas

- chave nova só para bundles: rejeitada pelo Owner, por simplicidade;
- adiar a assinatura para o EPIC-076: rejeitada, porque a chave já existe.

## Consequências e trade-offs

- a instalação precisa de um arquivo de chave para emitir bundles;
- comprometer a chave afeta tudo o que ela assina, não só os bundles.
