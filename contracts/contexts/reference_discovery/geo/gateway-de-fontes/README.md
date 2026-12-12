# Gateway de fontes (BC-005, EPIC-027 e EPIC-058)

Por onde toda fonte de referência remota passa (REQ-SRC-001, REQ-SRC-002, ADR-047).

## Política de saída (`egress-policy.schema.json` 1.0.0)

| Modo | O que alcança |
|---|---|
| `offline` (padrão) | nada; nem tentativa de conexão |
| `restricted` | só os hosts que os providers permitidos declaram para cada capacidade |
| `connected` | qualquer host público, ainda só para providers permitidos |

Nenhum modo alcança a rede interna (endereços privados, loopback, link-local, metadados de
nuvem). A exceção são as `trusted_networks` que a política lista, vazia por padrão, para
um espelho local. Toda requisição obedece aos `limits` (tempo de conexão, tempo total,
bytes, redirects) e aos `allowed_content_types`.

## Capacidades do provider (`provider-capabilities.schema.json` 1.0.0)

Um provider oferece **só** `search`, `metadata` e `download`, cada um com os hosts que
usa. Não existe capacidade de compra, pedido ou cobrança: um documento que declare uma é
recusado. Cada classe de ativo declara:
- `cost`: `free`, `paid` ou `unknown`;
- `authorization`: `none`, `account` ou `agreement`;
- `license`: id e URL, ou `null` quando desconhecida;
- `redistribution`.

### Versão 1.1.0: tipo de dado, direitos e codificação (EPIC-058 Lote 1)

Desde a 1.1.0, cada classe declara também (REQ-PUB-003, decisões D2 e D3):
- `data_kind`: `imagery` (imagem de referência) ou `elevation` (modelo de terreno);
- `rights`: o registro versionado dos termos:
  - `attribution`: texto de atribuição exigido pelo dono;
  - `commercial_use`: `allowed`, `forbidden` ou `unknown`;
  - `share_alike`: se os derivados precisam sair com a mesma licença;
  - `cache` e `transformation`: `allowed` ou `forbidden`;
  - `valid_until`: até quando esta revisão dos termos vale (não pode ser antes de
    `terms_reviewed_at`);
- `encoding`: só para `elevation` (`null` em `imagery`). Diz como o valor guardado vira
  valor físico: `valor = guardado × scale + offset`, mais `nodata`, `unit` (`m`) e
  `vertical_datum`. Nenhuma conversão de unidade fica no código: o FathomDEM guarda
  centímetros e declara `scale` 0,01.

Documentos 1.0.0 ainda são lidos, mas uma classe sem registro de direitos nunca é
adquirida (`rights_unrecorded_blocked`). O download devolve, junto com o arquivo, a
licença, a redistribuição e o registro de direitos da classe, para seguirem com o ativo.
Exemplo novo: `provider-capabilities-elevacao.example.json`, um MDT fictício em
centímetros, CC BY-NC-SA.

## Disponibilidade de uma oferta

`decide(oferta, provider, política)` devolve um estado e o motivo. Só `available` baixa:

| Estado | Quando |
|---|---|
| `offline_blocked` | a política é offline |
| `provider_not_allowed` | o provider não é permitido, ou a oferta é de outro provider |
| `unavailable` | o provider não oferece download |
| `unclassified_blocked` | a classe da oferta não foi declarada |
| `paid_blocked` | a classe é paga: o sistema nunca compra |
| `unknown_cost_blocked` | o custo é desconhecido |
| `requires_authorization` | exige conta ou acordo (sem credenciais por enquanto) |
| `unlicensed_blocked` | sem licença conhecida |
| `rights_unrecorded_blocked` | a classe não tem registro de direitos (documento 1.0.0) |
| `license_expired_blocked` | a revisão dos termos venceu (`valid_until` passou) |
| `host_not_allowed` | a URL não é https, traz credenciais ou porta, ou (no modo restrito) o host não é um dos declarados para download. Com redes confiáveis na política, http e porta passam aqui, e o download só os aceita se o nome resolver dentro delas |
| `content_type_blocked` | o tipo de mídia não é permitido |
| `too_large_blocked` | o tamanho declarado passa do limite |
| `available` | gratuito, sem autorização, licenciado, com direitos vigentes e dentro da política |

Se o host resolve para um endereço público é conferido na hora de baixar (abaixo).

Exemplos: a política padrão (offline), uma política restrita e um provider fictício
(`catalogo-exemplo`) com uma classe de cada tipo.

## Download seguro (Lote 2, anti-SSRF)

`adapters/sources/fetching.py`, função `fetch(url, política, hosts, quarentena)`:

1. **Offline:** com a política offline, nada é feito, nem resolução de nome.
2. **URL:** só https, sem credenciais na URL e, no modo restrito, só um host que o
   provider declara.
3. **Nome:** é resolvido **uma vez**, e todo endereço da resposta precisa ser público.
   Basta um endereço privado, de loopback, link-local (169.254.169.254, metadados de
   nuvem), compartilhado (100.64/10), multicast, reservado ou não especificado, inclusive
   o IPv4 embutido num IPv6 (mapeado, 6to4, Teredo ou NAT64), para a resposta inteira
   ser recusada. A exceção são as redes confiáveis da política, onde http e porta
   explícita também são aceitos.
4. **Conexão:** vai para o endereço validado, sem resolver de novo (anti DNS rebinding).
   O TLS continua verificando o certificado pelo nome do host.
5. **Requisição:** só GET, sem corpo e sem credenciais. Cada redirect é conferido de novo
   desde o passo 2, até `max_redirects`, e https nunca cai para http.
6. **Resposta:** só 200, com tipo de conteúdo permitido, sem compressão (contra
   decompression bomb) e com `Content-Length` válido. O corpo respeita o limite de bytes
   (o declarado e o real) e o prazo total, e é gravado em streaming na quarentena.
7. **Resultado:** o arquivo é nomeado pelo SHA-256 e conferido contra o SHA-256 da
   oferta, quando ela traz um.

Toda etapa vai para a auditoria, com a URL mascarada (sem credenciais e sem query
string, onde URLs assinadas vazam). Toda recusa levanta `Refused`, com um código e a
auditoria até ali, e não deixa nada na quarentena. Os códigos são: `offline_blocked`,
`host_not_allowed`, `address_blocked`, `redirect_blocked`, `too_many_redirects`,
`content_type_blocked`, `encoding_blocked`, `too_large`, `timeout`, `http_error`,
`checksum_mismatch` e `network_error`.

## Gateway por capacidades (Lote 3)

`adapters/sources/gateway.py`, classe `SourceGateway(política, providers, quarentena,
orçamento)`. Todo provider só alcança a rede por aqui. Um provider expõe as capacidades e
as ofertas, e não tem método de compra, pedido nem cobrança. Para cada download, o gateway:

1. decide a disponibilidade e recusa, com o estado, tudo o que não é `available`, antes de
   resolver qualquer nome;
2. recusa quando o orçamento da execução (downloads e bytes) acabou (`budget_exhausted`);
3. baixa pelo download seguro, limitado aos hosts de download do provider, ao menor
   entre o limite de bytes da política e o que resta do orçamento, e ao SHA-256 que a
   oferta declara;
4. desconta o orçamento e devolve o registro, com a auditoria.

O **catálogo estático** (`static-catalog.schema.json` 1.0.0) descreve um provider por
arquivo: as capacidades e as ofertas (classe, URL, tipo e, quando conhecidos, tamanho e
SHA-256). Serve aos testes e a um espelho local.

```bash
# lista as ofertas com a disponibilidade, sem rede
dsgeorref ops source-fetch CATALOGO.json --policy POLITICA.json
# baixa uma oferta pelo gateway, dentro do orçamento
dsgeorref ops source-fetch CATALOGO.json --policy POLITICA.json --asset ID \
  --quarantine QUARENTENA [--max-downloads N] [--max-bytes N]
```

Saída 0 quando listou ou baixou, 3 quando recusou (sem deixar nada na quarentena), 1 com
entrada inutilizável. Os providers reais (INPE, USGS e outros) chegam nos épicos de
providers e passam por este mesmo gateway.

## CRS da referência (EPIC-058 Lote 1, REQ-CRS-005, D6)

`adapters/crs.py`, funções `assess(crs, limites, alvo, declarado)` e
`assess_raster(arquivo, alvo, declarado)`; as regras ficam em `domain/crs`. Quando o CRS
da referência é conhecido, o sistema **reprojeta sozinho**: um tile do FathomDEM em
EPSG:4326 lido sob uma foto em EPSG:32723, uma referência no fuso UTM vizinho ou em
SIRGAS 2000. Ele recusa só quando reprojetar daria um resultado errado sem aviso:

| Problema | Quando |
|---|---|
| `missing` | o arquivo não tem CRS |
| `ambiguous` | o CRS não tem um código EPSG único |
| `mismatch` | o provider declarou um EPSG e o arquivo traz outro |
| `implausible` | a área cai fora de onde aquele CRS vale (margem de 1°) ou nem converte (metros UTM lidos como graus) |
| `roundtrip` | ir ao CRS de trabalho e voltar desloca um canto mais que 1 cm |

A resposta é `same` (nada a fazer), `reproject` (com a operação que será usada, nomeada
pelo PROJ, e o erro de ida e volta, para a lineage) ou `crs_blocked` (com o problema). A
referência recusada fica de fora com o motivo, e o lote segue. O pyproj não baixa grades
pela rede, então o resultado é reprodutível.

