# ADR-081 — Fila de lotes do servidor

- **Status:** `Accepted`
- **Aprovador:** `Project Owner` (decisões D2, D3 e D6 da SPRINT-009, 26/12/2026)
- **Bounded Contexts:** `BC-010` (fila), `BC-015` (instalação)
- **Épico:** `EPIC-113` (SPRINT-009, lote 3)

## Contexto

A cascata que georreferencia um lote inteiro só existe nos roteiros PowerShell de `infra/lots`, já provados com 103 fotos reais. O Owner decidiu que o servidor os chame, sem reescrever. Um lote leva horas e ocupa a placa de vídeo inteira.

## Decisão

- **Um lote por vez no servidor todo, por ordem de chegada.** Ninguém fura a fila. O banco recusa dois rodando.
- **Uma tabela própria, `jobs.lots`,** no mesmo contexto dos trabalhos. O `job` do BC-010 exige um ProcessingPlan e divide cada imagem em etapas com posse renovada a cada minuto; o lote é um processo externo só, de horas, que cuida das próprias etapas. Usar um no lugar do outro obrigaria a reescrever a cascata.
- **O servidor inicia `infra/server/lote.ps1`,** que prepara a câmera do tipo de foto e chama o `lote-completo.ps1`. Usa a placa de vídeo se houver uma que a biblioteca de IA aceite; senão, o processador.
- **As etapas são lidas do que os roteiros já escrevem:** mosaico, busca no Brasil, imagens de satélite, casamento, vizinhas e saída. Um teste confere que cada frase esperada continua nos roteiros. Os GeoTIFFs saem durante o casamento e as vizinhas; por isso não são uma etapa.
- **Tempo que falta:** pelos últimos cinco lotes deste servidor. Até haver um, por uma referência (`infra/server/tempos-0.1.0.json`), e a resposta diz qual das duas foi usada.
- **Cancelar encerra o lote em segundos,** com tudo o que ele iniciou, e os arquivos ficam. Continuar põe o lote no fim da fila; a busca e os downloads prontos não se repetem.
- **Servidor desligado no meio:** o lote volta ao lugar dele na fila e recomeça quando o servidor ligar. O arquivo `em-uso`, aberto enquanto o roteiro roda, evita dois processos na mesma pasta.
- **Quem pode:** quem pode modificar o projeto inicia, cancela e continua; o administrador cancela qualquer lote. Todos veem a fila; um lote de projeto que a pessoa não pode ver aparece só como lugar ocupado.
- **O e-mail do INPE** é o de quem pediu o lote. Vai só pelo ambiente do processo, nunca para arquivo nem linha de comando. Os segredos do servidor não vão para os roteiros.

## Limites

- As fotos e a pasta de saída precisam estar no mesmo disco, como os roteiros exigem.
- Escolher a pasta das fotos ainda é recusado no Windows; entra com a tela de novo lote (EPIC-033). Até lá a fila não tem por onde começar no servidor do Owner.
- A região aproximada informada pela pessoa entra com a mesma tela.
- O lote inteiro pela fila ainda não rodou com fotos reais: a prova é a do lote 8.
