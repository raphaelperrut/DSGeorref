# ADR-085 — Resultado do lote, histórico e etiqueta da caixa de fotografias

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (telas em 26/12/2026; arquivos, etiqueta, busca por MI e melhorias do mapa em 27/12/2026)
- **Bounded Contexts:** `BC-010` (lote), `BC-012` (entrega), `BC-007` e `BC-005` (etiqueta, fotos reduzidas), `BC-002` (permissão), `BC-016` (telas)
- **Épicos:** `EPIC-034` (#601) e `EPIC-084` (#606); SPRINT-009 (#1334), lote 7

## Contexto

O lote terminado mostrava a mesma página de enquanto rodava. Para saber o que deu certo, por que uma foto não deu e onde estavam os arquivos, era preciso abrir a pasta no servidor. Não havia uma lista dos lotes já feitos. E as fotografias em papel ficam em caixas: faltava algo que dissesse, na caixa, que folhas ela cobre.

## Decisão

- **D1, a pasta de saída é a fonte:** as telas leem `entrega` (`fotos.json`, `fotos.geojson`, `contorno.geojson`). Nada do resultado é copiado para o banco. Se a pasta foi movida ou apagada, a tela diz isso.
- **D2, Resultado:** cada foto é pronta, para revisar ou não georreferenciada, com data, precisão estimada, **como foi feito** numa linha (a imagem, o ano dela e se foi casada por IA) e, quando não deu, o motivo. A precisão é a mediana entre pontos da foto e da referência; não é medida no terreno, e a tela a chama de estimada. O laboratório de IA fica no EPIC-088.
- **D3, arquivos:** a tela lista os arquivos e mostra o endereço da pasta para copiar; uma página da web não abre pastas do computador. "Baixar tudo" pergunta em que pasta gravar, no Chrome e no Edge; nos outros navegadores vem um zip, feito enquanto é enviado, sem gravar nada no servidor. As originais só vão se a pessoa marcar. Só sai o que está na lista: outro nome, um atalho ou uma foto de outro lote respondem que não existe.
- **D4, Histórico:** os lotes terminados dos projetos que a pessoa vê, no mapa e em tabela, com **busca por MI ou INOM**, que acha todo lote que toca a folha. O administrador vê os de todos os projetos, inclusive privados, mas só abre os dos projetos abertos a ele.
- **D5, a etiqueta:** todo lote termina com um PDF de uma página junto das GeoTIFFs. O título é só a folha MI 1:100.000 com a maior parte da área das fotos e o INOM dela. Embaixo, a articulação, com o contorno de todas as fotos juntas, que pode passar da folha, e a localização no estado. O nome de cada folha fica sempre no centro dela, por cima do contorno. O PDF é escrito pelo próprio sistema, sem biblioteca nova. Uma falha nela não impede a entrega.
- **D6, o mapa:**
  - na busca, linhas do país, dos estados e do DF;
  - depois de ver todas as folhas, a tela diz que está **conferindo o lugar**, com a porcentagem dessa conta. Antes, o número voltava de 100% e parecia ter recomeçado;
  - achado o lugar, o mapa se aproxima dele e mostra a área em que as imagens de satélite são procuradas: a mesma que `lot-references` pede;
  - no resultado, cada foto aparece reduzida no lugar dela. É feita quando alguém olha pela primeira vez, só com o lote terminado, e fica em `mapa/fotos`, na pasta do lote.

## Limites

- Lotes terminados antes desta decisão não têm `contorno.geojson`: entram na tabela do Histórico, mas não no mapa nem na busca por folha.
- **Lote pequeno:** 7 fotos de Piracanjuba não foram achadas na busca nacional; as mesmas 7 com outras 7, sim (folha 2336, 30 pontos, 20 minutos). Girar o mosaico das 7 em −5, 0 e 5 graus, sobre a folha certa, deu 0 ponto. A busca não mudou; quando ela não acha, a tela recomenda juntar mais fotos vizinhas.
- O mapa de ruas do Histórico precisa de internet no computador de quem olha. Os contornos aparecem sem ela.
