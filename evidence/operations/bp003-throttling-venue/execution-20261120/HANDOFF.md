# TASK-0772 / STORY-0769 — venue 2.1.0 executado em desenvolvimento

Baseline `ce5a8925d9603cd0eec2d8c482a15824ddee63bf`, confirmada com `git fetch origin main`. A implementação partiu de `0f1a55603a724ea05a472447ea6580843c6f46aa`. Hardware 2.1.0, workload 2.0.1. Foram executadas duas janelas de startup/readiness para desenvolvimento, com uma sonda HTTPS por janela.

## RAM física, CPUs, swap e I/O

A primeira tentativa parou com 8.516.370.432 bytes de backing, abaixo de 9.126.805.504 bytes. A rechecagem a pedido do operador encontrou 10.872.451.072 a 11.036.708.864 bytes. Imediatamente antes das duas janelas concluídas, o backing foi 10.981.212.160 e 11.003.326.464 bytes. O cálculo soma memória disponível do Windows e working set residente atribuído ao `vmmemWSL`.

| Domínio | Memory max/low efetivo | CPUs efetivas | Swap max |
| --- | ---: | --- | ---: |
| Target pai | 8 GiB, min também de 8 GiB | 6–9, quota de 4 | 0 |
| API | 2 GiB | 6–7, quota de 2 | 0 |
| PostgreSQL | 4 GiB | 8–9, quota de 2 | 0 |
| OS/measurement | 2 GiB | 6–9, sob a quota do pai | 0 |
| Generator | 512 MiB | 4–5, quota de 2 | 0 |

Os cpusets foram lidos do cgroup v2 e confirmados em `/proc/1/status`. A raiz delegada permitiu afinidade disjunta, e rejeitou a solicitação de partição exclusiva com `Invalid cpu list in cpuset.cpus.exclusive`. As leituras dos dois cgroups e a árvore do Docker confirmaram o generator fora do target. A janela mede a alocação e a ausência de interferência material observada durante readiness, sob a topologia do host registrada. `memory.swap.current`, `pswpin`, `pswpout` e contadores OOM permaneceram em zero nas duas janelas.

WAL e dados ficaram no mesmo ext4 local. O Docker usa VHDX em NVMe, com mais de 100 GiB livres nas duas camadas antes de cada janela. Os contadores cumulativos de disco, I/O por cgroup e PSI estão em `development-final.json`. O PSI completo de I/O do target cresceu 2.328 µs na primeira janela e zero na segunda, em cerca de seis segundos de observação por janela. O generator fez quatro leituras totalizando 36.864 bytes na primeira janela e zero operações atribuídas na segunda. A média de leitura/escrita no disco físico foi aproximadamente 0,176/0,044 ms e 0,189/0,054 ms, calculada pelos deltas dos contadores e bases PerfDisk. As duas sondas e consultas completaram sem expiração. Não houve carga de benchmark.

## Runtime, readiness e persistência

- Os quatro wheels atualizados foram obtidos dos URLs congelados e conferidos pelos hashes do `uv.lock`. Seus payloads descompactados coincidiram com o cache da validação do PR #1071. Os demais payloads do cache foram conferidos contra o manifesto anterior. Ao todo, 54 distribuições em cache foram verificadas.
- O materializador consumiu o archive da baseline com hashes exatos de `uv.lock` e `pyproject.toml`, artefatos pinados CPython 3.12.13 e uv 0.12.19 e sync frozen offline de 37 distribuições. `uv pip check` passou e o SHA-256 do lock foi conferido antes e depois. O Cosign pinado verificou ao vivo a assinatura da base OCI, o certificado do workflow e a inclusão no log de transparência. A imagem PostgreSQL upstream foi utilizada pelo digest do contrato de ABI smoke. A assinatura observada é a da base nativa, com o overlay da aplicação vinculado separadamente pelo Git archive e lock.
- As duas janelas tiveram listener `127.0.0.1:8443`, uma resposta 401 no endpoint de logout sem sessão e TLS 1.3 com hostname e certificado verificados. A API usou o factory de desenvolvimento e a fixture histórica com `approved=false`.
- A primeira janela gravou e confirmou um marcador de persistência vinculado ao certificado. A segunda leu o marcador e o marcador histórico no mesmo volume existente `task0772-readiness_pgdata`, sob outro ID de contêiner. PostgreSQL 18.4 registrou conectividade e `fsync`, `synchronous_commit`, `full_page_writes` e checksums ativos. Os serviços novos e o cgroup da tarefa foram removidos ao final. O volume dedicado de readiness e o volume do smoke histórico `bp003-venue-20261115_pgdata` foram preservados.

O fingerprint das duas janelas de desenvolvimento é `e4624e03e8e2f64627150c56ac258c4251ba035c1d1b2ca2f73c8bb9c5f6e47c`. O manifesto usa JSON UTF-8 compacto, chaves ordenadas e SHA-256. Inclui hashes dos arquivos operacionais, source archive, lock, configuração de TLS e limites efetivos. A configuração ficou igual nas duas janelas, com IDs de contêiner distintos. O fingerprint de qualificação BP-003 permanece pendente.

## Testes e bloqueios restantes para qualificação

Os 19 testes de native stack passaram. `make verify` completo passou com Node 24.20.0 e pnpm 10.26.1 em uma cópia temporária LF, com as imagens de serviço da CI e portas loopback descartáveis. Consulte `verification.txt` para as falhas ambientais isoladas e a execução final.

- **AC-ISSUE-0876-04/05.** As fontes consultadas e a fixture operacional disponível fornecem somente o perfil de desenvolvimento, que o código rejeita no modo aprovado. O Owner precisa indicar o artefato Argon2id/sessão existente com versão, digest e procedência.
- **AC-ISSUE-0876-04/05.** O perfil pede digests assinados da API e do PostgreSQL no fingerprint. O Cosign verificou a base OCI nativa da API. No digest upstream do PostgreSQL, `cosign tree` no registro público retornou zero artefatos de supply chain. O lock nativo autoriza esse digest para ABI smoke. Para qualificação, falta evidência de assinatura aceita para o PostgreSQL, ou um digest PostgreSQL já aprovado com assinatura verificável. A execução de desenvolvimento e a persistência observada usam o digest pinado de smoke.

Vincular as duas entradas aprovadas e repetir as sondas e a captura do fingerprint de qualificação. Nenhum benchmark, promoção de AP-003 ou PR foi realizado.

## Reprodução

1. Confirmar os hashes de Python, uv, lock, pyproject e wheels registrados em `runtime-and-preflight.json`. Em volumes de aplicação/runtime dedicados ainda vazios, executar `python -B infra/benchmarks/bp003-throttling-venue/materialize.py <diretório dos quatro wheels>`.
2. Confirmar que o volume PostgreSQL externo `task0772-readiness_pgdata` está livre de consumidores e que o volume de configuração dedicado está presente. Executar `python -B infra/benchmarks/bp003-throttling-venue/reproduce.py <novo-arquivo.json>`. O script valida RAM e armazenamento, reaproveita o volume e remove somente contêineres de readiness e o cgroup desta execução.
3. Conferir duas janelas com lotes diferentes de contêineres, o mesmo marcador e recursos efetivos iguais. Ver `development-final.commands.jsonl` para comandos e saídas. As tentativas anteriores ficam registradas na mesma pasta.

**READY_FOR_QA=NO** para a qualificação completa. A execução de desenvolvimento, o preflight, a materialização e o reprovisionamento de desenvolvimento têm evidência rastreável nesta pasta.
