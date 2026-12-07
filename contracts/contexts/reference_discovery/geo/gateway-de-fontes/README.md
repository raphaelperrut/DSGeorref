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
| `host_not_allowed` | a URL não é https, traz credenciais ou porta, ou (no modo restrito) o host não é um dos declarados para download |
| `content_type_blocked` | o tipo de mídia não é permitido |
| `too_large_blocked` | o tamanho declarado passa do limite |
| `available` | gratuito, sem autorização, licenciado e dentro da política |

Se o host resolve para um endereço público é conferido na hora de baixar (Lote 2, anti-SSRF).

Exemplos: a política padrão (offline), uma política restrita e um provider fictício
(`catalogo-exemplo`) com uma classe de cada tipo.
