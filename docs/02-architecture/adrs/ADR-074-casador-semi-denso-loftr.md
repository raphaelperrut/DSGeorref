# ADR-074 — Casador semi-denso LoFTR entre o esparso e o denso

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (decisões D1–D8 do EPIC-112 em 21/12/2026; D1 e D3 revistas em 22/12/2026, com o Lote 0)
- **Owner normativo:** `ADR-074`
- **Bounded Context:** `BC-009` — Recuperação Assistida por IA e Governança de Modelos. O casamento continua no `BC-006` e a triagem no `BC-005`.
- **Relacionadas:** ADR-009 (IA como capabilities), ADR-048 (SGV), ADR-051 (escalonamento), ADR-052 (ModelPacks), ADR-055 (casamento híbrido), ADR-073 (triagem nacional)
- **Requisitos:** `REQ-AI-018`

## Contexto

O escalonamento "esparso → semi-denso → denso" estava previsto sem modelo para o segundo degrau. As 14 fotos do AST-10 de Piracanjuba-GO, de 1964, mostraram a falta: a triagem com SIFT não deu candidata e o DISK + LightGlue quase não achou correspondências contra CBERS, TM e SPOT.

O Lote 0 comparou os casadores nas mesmas entradas, a 20 m/px (números completos na #1312):

| Casador | TM | MSS | CBERS |
|---|---|---|---|
| LoFTR outdoor | 14 de 14 | 14 de 14 | 9 de 14 |
| DISK + LightGlue | 3 de 14 | 0 de 14 | 0 de 14 |

As posições do LoFTR concordam entre as três fontes. No AST-10 com gabarito ele empata ou melhora. Na triagem, os dois casadores puseram a folha certa em primeiro lugar entre 43, o LightGlue com mais folga.

## Decisão

- **D1:** o degrau semi-denso é o **LoFTR outdoor** original (Apache-2.0). O MatchAnything e o EfficientLoFTR ficaram sem conclusão no Lote 0 e não entram.
- **D2:** roda em ONNX Runtime, em CPU, como o DISK + LightGlue. O produto nunca importa PyTorch. Os pesos dos autores são convertidos uma vez por `tools/modelpacks/export_loftr_onnx.py`, e o resultado é um ModelPack com SHA-256 por arquivo. O pack entra como `provisional`; quem o promove é o benchmark do Lote 3.
- **D3:** no georreferenciamento, o LoFTR entra depois que o DISK + LightGlue não resolve o par. Na triagem nacional entram os dois casadores (decisão do Owner em 22/12/2026), e o perfil declara quais e em que ordem. A ordem sai da medição do Lote 2 (LoFTR sozinho, DISK + LightGlue sozinho e os dois em sequência): posição da folha certa, folga para as erradas e tempo. As duas ligações são do Lote 2.
- **D4:** na triagem, cada folha é casada com uma margem em volta, e o orçamento de tempo fica no perfil.
- **D5:** a IA só ranqueia ou propõe candidatos. Quem julga é o SGV, o mesmo de sempre.
- **D6:** o experimento do Lote 0 veio antes do código e decidiu a D1 e a D3.
- **D7:** benchmark final com o AST-10, Piracanjuba e a triagem às cegas.
- **D8:** *retrieval* (NetVLAD, DINOv3) fica fora; avaliar depois.

## Implementação do Lote 1

- **Três modelos ONNX:** características de uma imagem, casamento grosseiro e refino. A escolha das correspondências (softmax duplo e melhores mútuos) fica no runner, em numpy e por blocos, porque o número delas depende dos dados e a matriz inteira teria 117 milhões de valores em 832 px.
- **Endereço no manifesto:** `url` aponta para o checkpoint original, de onde os arquivos convertidos vieram. Ninguém publica os convertidos; quem precisa deles roda a ferramenta. Com as mesmas versões, a conversão dá os mesmos bytes.
- **Tamanho:** a foto precisa caber em 832 px na resolução de trabalho (17 m/px ou mais grosso para uma foto do AST-10). Maior que isso, o par é recusado com esse motivo. Uma janela de referência maior é cortada em ladrilhos de 832 px com sobreposição de pelo menos 352 px, e cada célula da foto fica com a melhor correspondência entre eles.
- **Convenção de pixel:** o LoFTR põe o centro do pixel 0 em 0,5; o runner devolve a convenção do casamento (centro em 0,0).
- **Equivalência:** em dois pares reais, as posições do runner diferem das do modelo original em no máximo 0,00004 px.
- **Registro 1.3.0** (casador `loftr`) e **catálogo de capabilities 1.4.0** (`ia-loftr@1.0.0`). O casador esparso não mudou.

## Implementação do Lote 2: a cascata

- **Escalonamento:** o `georef-escalate` com o pack do LoFTR parte da rodada do DISK + LightGlue e dos vereditos dela (`escalation` 1.1.0, campo `checkpoint`). As regras são as do ADR-051: só escala o par sem homografia ou rejeitado pelo SGV; revisável vai para a pessoa.
- **Pasta à parte:** a rodada do LoFTR tem candidatos, vereditos, proveniência e entrega próprios, porque a proveniência tem um casador por rodada. Na `reference-cascade` ela conta como mais uma tentativa, e a D17 do ADR-068 escolhe.
- **Roteiros:** `-PackLoftr` no `lote-operacional.ps1` e no `lote-cascata.ps1`. Sem ele, nada muda.

## Consequências

- Um plano feito com o catálogo 1.3.0 precisa ser planejado de novo.
- O tempo por par fica em 13 a 16 s em duas CPUs, parecido com o do casador esparso, e em 45 s quando a janela de referência pede quatro ladrilhos.
- O pico de memória medido foi de 2,7 GB com um ladrilho e 3,3 GB com quatro.
- Os pesos são outra instalação opcional, com 63 MB.
