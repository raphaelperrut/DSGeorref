# Gateway de fontes (BC-005, EPIC-027)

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
| `host_not_allowed` | a URL não é https, traz credenciais ou porta, ou (no modo restrito) o host não é um dos declarados para download. Com redes confiáveis na política, http e porta passam aqui, e o download só os aceita se o nome resolver dentro delas |
| `content_type_blocked` | o tipo de mídia não é permitido |
| `too_large_blocked` | o tamanho declarado passa do limite |
| `available` | gratuito, sem autorização, licenciado e dentro da política |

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
