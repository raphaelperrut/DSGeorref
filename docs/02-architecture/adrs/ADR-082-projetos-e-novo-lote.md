# ADR-082 — Projetos, acesso e novo lote

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (telas 1, 2 e 8 e rodadas de decisão da SPRINT-009, 26/12/2026)
- **Bounded Contexts:** `BC-016` (telas), `BC-002` (acesso), `BC-003` (projetos e pastas), `BC-005` (região), `BC-010` (lote)
- **Épico:** `EPIC-033` (SPRINT-009, lote 4)

## Contexto

O servidor já tinha contas (ADR-080) e a fila de lotes (ADR-081), mas nenhuma tela para começar um lote, e escolher pasta era recusado no Windows. O Owner aprovou três telas: projetos e fila, novo projeto e novo lote.

## Decisão

- **Todo cadastrado cria projeto,** e quem cria é o dono. Isso substitui a regra de 21/11/2026, em que só o administrador criava. O administrador não vê projeto privado alheio nesta tela.
- **Público ou privado é um fato do acesso,** guardado pelo BC-002 (`identity.project_visibility`), não um campo do projeto. Num projeto público, quem tem conta entra como `viewer`; todas as regras que já existiam para esse papel valem sem mudança. Projeto sem registro é privado, então os que já existiam ficaram como estavam.
- **A lista de pessoas é dita inteira** (`PUT /projects/{projectId}/access`): o que a tela mostra ao salvar é o que fica. Os papéis oferecidos são "Só ver" (`viewer`) e "Ver e modificar" (`editor`).
- **O projeto guarda os padrões das fotos** (tipo, resolução e década), e cada lote começa com eles.
- **O lote é conferido antes de existir** (`POST /projects/{projectId}/lot-checks`): fotos da pasta, espaço e região, cada parte com a sua resposta. O espaço é a mesma conta do `lote-cabe.ps1` (ADR-077).
- **Se não couber, a tela para e dá a opção de seguir,** como na ADR-077 D1.
- **As pastas oferecidas são as do disco da pasta de saída,** o único que serve, porque a entrega usa hard links. O servidor cadastra esse disco sozinho ao ligar e quando a pasta de saída muda. A pessoa pode navegar ou escrever o endereço.
- **No Windows, cada passo do caminho é olhado sem ser seguido** (`walking.py`): atalho, junção e qualquer ponto de nova análise são recusados, e também nomes que o Windows leria como outra coisa. Pastas ocultas e de sistema não aparecem.
- **A região é uma pista, nunca um limite.** A pessoa escreve um município ou uma folha MI, e a busca começa nas folhas em volta (duas de distância, com o perfil `triagem-em-volta`). Se nada for achado ali, o mesmo lote procura no Brasil inteiro. Errar a região custa minutos, não o lote.
- **Nenhum modo técnico é pedido** (REQ-AI-011): qual IA, qual limiar e a placa de vídeo são escolhas do sistema. A tela diz o que vai fazer e por quê: o padrão do projeto, onde a busca começa, quanto ocupa e que lugar terá na fila.

## Dados

As sedes dos municípios vêm de `github.com/kelvins/municipios-brasileiros` (MIT), cópia de dados do IBGE. Só nome, UF e coordenada entram no repositório.

## Limites

- Entre olhar e abrir uma pasta no Windows, quem já pode escrever nela conseguiria trocá-la. Essa pessoa também pode mudar as próprias fotos.
- O município vale pela sede. Num município muito grande, a folha da sede pode ficar longe das fotos; aí vale o número da folha, ou a busca no Brasil inteiro.
- O desenho aprovado previa também "Ver, modificar e apagar". Como nada no sistema apaga projeto ou lote ainda, a opção não aparece; ela entra quando houver o que apagar.
- Enquanto a tela do lote não chega (EPIC-032), cancelar e continuar ficam na linha do lote, em Projetos.
- O disco do servidor só é navegável por quem é dono ou modifica algum projeto; como todos podem criar projeto, isso inclui qualquer cadastrado.
