# ADR-062 — Ortorretificação por câmera e MDT como produto padrão

- **Status:** `Accepted`
- **Baseline:** `EPIC-111 Lote 1 (#1225)`
- **Aprovador:** `Project Owner`
- **Owner normativo:** `ADR-062`
- **Boundary independente:** `SIM`
- **Decisões em aberto:** `Nenhuma`
- **Bounded Contexts:** `BC-006` — Georreferenciamento, `BC-005` — Descoberta e Aquisição de Referências (MDT)

## Contexto

A homografia supõe terreno plano. No corpus AST-10, as fotos têm relevo mediano de 444 m
(development) e 260 m (validation), e o erro mediano da homografia nos pontos de verificação é
de 104 m e 40,6 m. Em 12/12/2026, um experimento com a câmera do levantamento e o FathomDEM
deu outro resultado: com a pose ajustada sobre as mesmas correspondências da IA e a focal fixa
da câmera, o erro caiu para 16,2 m e 26,6 m. Ele melhora em 21 de 22 fotos. Nas três fotos
planas, a câmera empata com a homografia. O Owner decidiu que a ortorretificação passa a ser o
produto padrão (#1225).

## Decisão

- **A homografia projetiva continua sendo o modelo canônico de estimação e verificação.** Ela
  é sempre estimada. O SGV continua julgando só ela (ADR-045 e ADR-046), sem mudança nem
  recalibração. A homografia dá a área provável da foto e é a reserva.
- **A ortofoto (câmera e MDT) é o produto padrão de exportação, sob uma regra explícita.**
  Ela sai só de uma homografia aceita pelo SGV e só quando três condições se cumprem:
  - o relevo medido no MDT dentro da área provável (amplitude entre os percentis 2 e 98)
    atinge o limiar do perfil;
  - a pose da câmera passa nas suas verificações de plausibilidade (altitude, inclinação,
    erro de reprojeção, número e distribuição de pontos);
  - o MDT cobre a área.

  Se uma delas falhar, o produto é a homografia. O motivo fica registrado.
- **Só o produto escolhido é renderizado.** A pose da câmera e a decisão, com o motivo, ficam
  sempre registradas, e a outra versão pode ser renderizada sob demanda.
- **A pose da câmera fica num documento próprio** (`camera-pose`), ao lado do candidato e
  ligado a ele por SHA-256, como o `gcp-selection` do EPIC-052. O candidato de homografia e o
  SGV não mudam.
- **A geometria interna vem de um perfil de câmera versionado.**
  - O projeto AST-10 usa o perfil `ast10-kc1b`: Fairchild KC-1B, lente Planigon, focal de
    152,4 mm e varredura a 600 dpi, o que dá uma focal de 3600 px; ponto principal no centro,
    sem distorção.
  - Um projeto de outro acervo não herda esses valores. A focal é estimada das próprias
    imagens, dentro dos limites que o perfil declara.
  - A medição das marcas fiduciais (orientação interna exata) fica para outro épico.
- **A pose é ajustada por PnP robusto (USAC_MAGSAC)** sobre as correspondências, com a
  altitude de cada ponto de referência tirada do MDT. O conjunto de pontos (correspondências
  completas ou inliers da homografia) é escolhido por benchmark.
- **A ortofoto herda a licença e a atribuição do MDT.** Com o FathomDEM (CC BY-NC-SA 4.0), elas
  vão na proveniência e nas tags do COG de entrega. Trocar o MDT troca a licença.
- Os limiares (relevo, altitude, inclinação, reprojeção, pontos) ficam num perfil provisório e
  versionado, nunca no código.

## Invariantes

- o SGV continua sendo a única autoridade de aceitação geométrica; nenhuma ortofoto sai de uma
  homografia que o SGV não aceitou;
- a escolha entre ortofoto e homografia é determinística, registrada e explicada;
- a pose da câmera e a ortofoto preservam a semântica de pixel como área e de coordenadas da
  ADR-041;
- nenhum MDT, imagem do corpus ou gabarito entra no repositório;
- detalhes locais e reversíveis pertencem a perfis, contratos e issues.

## Alternativas consideradas

- manter a homografia como produto e a ortofoto como opcional: rejeitada pelo Owner, porque o
  ganho medido é grande na maior parte das fotos;
- ortofoto em tudo, sem regra: rejeitada, porque nas fotos planas não há ganho e o modelo de
  câmera não teria uma salvaguarda explícita;
- escolher foto a foto pela validação cruzada interna dos casamentos: rejeitada, porque os
  inliers já vêm filtrados pela homografia (acertou 18 de 22 e errou caro na foto 8450);
- estender o SGV para julgar a câmera: adiada, porque exigiria recalibrar o SGV, e a
  homografia aceita continua sendo a salvaguarda.

## Consequências e trade-offs

- o produto padrão depende de um MDT e de um perfil de câmera; sem eles, sai a homografia;
- cada foto ganha uns segundos de processamento (~1 a 1,5 s medidos: leitura do MDT e
  renderização);
- a ortofoto carrega a licença do MDT, que hoje restringe o uso comercial;
- a ADR-045 continua vigente: esta ADR acrescenta a regra do produto, sem tirar da homografia
  o papel de modelo canônico de estimação e verificação.

## Dependências arquiteturais

`ADR-041`, `ADR-042`, `ADR-045`, `ADR-046`, `ADR-047`, `ADR-056`

## Gate de mudança

Mudar quem decide o produto (por exemplo, o SGV passar a julgar a câmera), o formato público
da pose ou da decisão, ou a relação com o SGV exige uma ADR substituta. Limiares, perfis de
câmera e o MDT usado seguem perfis, contratos e issues.

## Verificação de conformidade

- os testes canônicos dos requisitos REQ-ORT-001 a REQ-ORT-004 passam no commit candidato;
- o benchmark do EPIC-111 compara ortofoto, homografia e produto escolhido em development e
  validation_protected;
- contratos, perfis, testes e evidências vão versionados no mesmo commit candidato.

## Emenda de 19/12/2026: ortofoto de homografia revisável (D22)

Decidido pelo Owner no fechamento do EPIC-059. Na rodada do EPIC-111, fotos revisáveis tinham a câmera em 11 a 35 m e ficavam na homografia, de ~100 m, porque a regra exigia o aceite do SGV. Na cascata de fontes do EPIC-059, as fotos recuperadas saíram quase todas revisáveis.

- Uma homografia **revisável** pelo SGV pode virar **ortofoto** quando passa em todo o resto da regra: MDT cobrindo a área, relevo de pelo menos o limiar do perfil e câmera dentro da tolerância (altitude, inclinação, reprojeção mediana, número de pontos). O motivo registrado é `orthophoto_reviewable`, e a proveniência leva o veredito do SGV.
- Uma revisável que não passa continua sem produto. Ela não cai na homografia, porque a homografia dela não foi aceita. **Rejeitada nunca vira produto.**
- A regra é opção do perfil: `ortho-profile` 1.2.0, `accept_reviewable`. O `ortorretificacao-0.3.0` a liga e passa a ser o padrão do `ops project-setup`. Projetos com o 0.2.0 (1.1.0) seguem como antes.
- O `georef-render --project` passa a renderizar a revisável, só como ortofoto. O `georef-evaluate --project` mede a câmera e o produto também das revisáveis.
- Fica para depois: o resultado do lote (`lot-results`) ainda conta como utilizável só a aceita, a aprovada e a recuperada pelo grafo.


## Emenda de 22/12/2026: a imagem sem pixel quadrado (EPIC-112 Lote 3)

Nas 14 fotos de Piracanjuba, a ortofoto encaixava pior nas vizinhas que a homografia. A imagem digitalizada do rolo R-39 tem a escala na altura cerca de 1,3% menor que na largura, e a câmera supunha pixel quadrado. Os valores estimados foto a foto são coerentes dentro de cada rolo e entre a CBERS e o TM.

- A pose ganha a **afinidade da imagem** (proporção e cisalhamento), estimada por foto junto com a posição e a orientação. A focal e o ponto principal continuam os do perfil da câmera.
- É opção do perfil: `ortho-profile` 1.3.0, `fit.refine`. O `ortorretificacao-0.4.0` a liga e passa a ser o padrão do `ops project-setup`. Projetos feitos com o 0.3.0 seguem como antes, até rodar o `project-setup` de novo.
- No TM, a distância mediana entre vizinhas foi de 31,9 m pela homografia, 46,5 m pela câmera de pixel quadrado e 9,3 m pela câmera com afinidade.
- O limite de relevo do `ortorretificacao-0.4.0` continua em 200 m.

## Emenda de 23/12/2026: ortofoto a partir de 150 m de relevo

Decidido pelo Owner. O limite de 200 m vinha da câmera de pixel quadrado. Com a afinidade da imagem, a ortofoto encaixa melhor também em relevo menor: na mistura de CBERS e TM da segunda cascata de Piracanjuba, a distância mediana entre vizinhas foi de 32,2 m só com homografia, 25,2 m com o limite de 200 m e 13,9 m com o de 150 m. O relevo das 14 fotos vai de 158 a 235 m, então as 14 saem em ortofoto.

- O `ortorretificacao-0.5.0` traz o limite de 150 m e passa a ser o padrão do `ops project-setup`. O resto é igual ao 0.4.0.
- Medido num lote só, sem gabarito: o limite segue provisório. Abaixo de 150 m não foi medido.
