# TASK-0772 / STORY-0769 — preflight BP-003 em 2026-11-20

O preflight bloqueou o provisionamento antes da primeira janela. O melhor backing físico observado foi 6.387.904.512 bytes (5,95 GiB), abaixo dos 9.126.805.504 bytes (8,5 GiB) exigidos para o target e o generator no mesmo host. Nenhum contêiner foi iniciado, reiniciado ou reconfigurado nesta execução. Benchmark, calibração e promoção de AP-003 ficaram fora da execução.

## Baseline

- `git fetch origin main` e `git ls-remote --heads origin refs/heads/main` confirmaram `ce5a8925d9603cd0eec2d8c482a15824ddee63bf`. Não houve commits adicionais sobre a referência solicitada.
- O PR #1073 integrou hardware 2.1.0 e workload 2.0.1. O PR #1074 alterou os bytes de `uv.lock` e `pyproject.toml` usados pelo binding local anterior. A STORY-0769 e a TASK-0772 versionadas nessa baseline definem os critérios operacionais da ISSUE-0876.
- A branch anterior `codex/task-0772-final-readiness` (`d875d4c24820dcee7746973f69fd4e882538da2e`) preserva os procedimentos do venue de 16 GiB. Este registro acrescenta somente evidência de preflight nova, diretamente sobre a baseline confirmada.

## Observações

| Verificação | Resultado observado | Limite da evidência |
| --- | --- | --- |
| RAM física | Windows 11 Pro build 26300 com 34.081.755.136 bytes visíveis. As três amostras registraram 5,82 a 5,95 GiB de backing disponível ou já residente no WSL. | O backing medido ficou abaixo de 8,5 GiB nas três amostras. |
| CPU e cgroup v2 | Guest x86_64 em WSL2 com 24 CPUs. Os cgroups existentes expõem `0-1` na API, `2-3` no PostgreSQL e `4-5` no generator, todos com quota de 2 CPUs. Nenhum declara `CgroupParent`. | Sem reserva coletiva efetiva do target ou janela de isolamento 2.1.0. |
| Memória e swap | `memory.max` igual a 4 GiB na API, 8 GiB no PostgreSQL e 256 MiB no generator. `memory.swap.max` igual a 4 GiB, 8 GiB e 256 MiB, respectivamente. `memory.swap.current`, `oom` e `oom_kill` iguais a zero na amostra. O guest registrou `pswpin=0` e `pswpout=0`. | Os limites em execução divergem do perfil 2.1.0. A amostra pontual não demonstra swap durante uma janela de readiness. |
| Armazenamento | 127.536.680.960 bytes livres em C: no NVMe FORESEE XP2000F512G. O VHDX do Docker está em C:. O volume do PostgreSQL registra 966.175.804 KiB livres no ext4 `/dev/sde`, montado em `rw,relatime`, com scheduler `none`. | Meio e espaço passaram no preflight. A avaliação de I/O e durabilidade após reprovisionamento ficou pendente. |
| PostgreSQL | O contêiner existente reportou 18.4. `pg_isready` aceitou conexões em `127.0.0.1:5432`. `SELECT 1` retornou 1. `fsync`, `synchronous_commit`, `full_page_writes` e `data_checksums` estavam `on`. | O diretório ativo `/var/lib/postgresql/18/main` fica no volume existente. A persistência após recriação ficou pendente. |
| Runtime e API | O doador executou CPython 3.12.13 e uv 0.12.19. O contêiner `api-domain` existente apresentou processo Python sem listener observado no TCP IPv4 consultado. | Python/uv foram observados no doador. A API da baseline, o lock frozen aplicado, TLS e readiness ficaram pendentes. |
| Imagem | O digest local da base OCI corresponde ao digest aprovado `sha256:9a74e4712b6943b1f4a16c9920dfb7a4c901fca9936cbf374150bdf01747541d`. `infra/images/native-stack.resolved.yaml` registra `signature_verification: PASS`, o bundle `sha256:a72d7eaf5dbb8bc0d4c2f62d99c947587b02410676912f2fa7c978a1af52de7f` e o índice Rekor `2899960425`. | A evidência de assinatura é a do registro integrado para a base OCI. A aplicação da baseline ainda precisa ser materializada e vinculada à base. |

O cálculo do backing usa `AvailableBytes + WorkingSet` de `vmmemWSL`. O PID 26128 foi correlacionado entre as classes de processo na primeira amostra. A outra instância `vmmem` tinha working set zero nas três amostras. Foram excluídos os bytes privados e a capacidade virtual anunciada pelo guest. A menor diferença até o total exigido foi de 2.738.900.992 bytes (2,55 GiB).

`VENUE_FINGERPRINT` fica ausente porque o preflight parou antes do provisionamento. As saídas em `preflight.json` identificam o ambiente inspecionado e os comandos abaixo permitem repetir o diagnóstico.

## Bloqueios e correção mínima

- **AC-ISSUE-0876-02 e AC-ISSUE-0876-04.** Disponibilizar backing físico suficiente no host autorizado, em nova amostra imediatamente anterior à janela. Confirmar pelo menos 9.126.805.504 bytes para o target de 8 GiB e o generator externo de 512 MiB. Em seguida, aplicar os limites 2/4/2 GiB e 512 MiB na configuração do venue e ler os cgroups efetivos, inclusive o limite de swap e o cpuset. Nenhuma mudança de hardware ou de configuração global é indicada pelas amostras.
- **AC-ISSUE-0876-04 e AC-ISSUE-0876-05.** O `uv.lock` do doador tem SHA-256 `bd70e02748e7f09b5ca7fd544862f3b7d1deec30365a65c66552795839ce5cf2`. A baseline tem SHA-256 `358e964f0babbd33e0769fb56378bc90c710d9f5611c763919e479d22a70efac`. Reaplicar o materializador frozen existente em volumes novos do venue com os bytes de `ce5a892`, verificar os bindings e usar os parâmetros de segurança aprovados exigidos pela Story para a janela. Depois, repetir o startup e confirmar TLS e persistência com os procedimentos existentes.

## Repetição do preflight

No PowerShell do host autorizado, com acesso ao Docker e ao WSL, registrar os resultados abaixo. Para consultar o PostgreSQL existente, usar o `pg_isready` e as consultas somente de leitura `SELECT 1`, `SHOW fsync`, `SHOW synchronous_commit`, `SHOW full_page_writes`, `SHOW data_checksums` e `SHOW data_directory`.

```powershell
git ls-remote --heads origin refs/heads/main
Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory | Select-Object AvailableBytes,PagesInputPersec,PagesOutputPersec
Get-CimInstance Win32_PerfFormattedData_PerfProc_Process | Where-Object Name -like 'vmmem*' | Select-Object Name,IDProcess,WorkingSet,PrivateBytes
Get-Volume -DriveLetter C | Select-Object DriveLetter,SizeRemaining,FileSystem
Get-Partition -DriveLetter C | Get-Disk | Select-Object FriendlyName,BusType,FirmwareVersion
docker info --format '{{.CgroupDriver}} {{.CgroupVersion}} {{.DockerRootDir}} {{.NCPU}} {{.MemTotal}}'
wsl -d docker-desktop -- sh -c 'cat /proc/meminfo; grep "^pswp" /proc/vmstat; df -kT /mnt/docker-desktop-disk'
foreach ($id in @(docker ps --filter name=bp003-venue --format '{{.ID}}')) {
    docker inspect --format '{{.Name}} {{.Config.Image}} parent={{.HostConfig.CgroupParent}}' $id
    docker exec $id sh -c 'cat /proc/1/cgroup; grep "^Cpus_allowed_list:" /proc/1/status; for f in memory.max memory.low memory.swap.max memory.swap.current memory.events cpu.max cpuset.cpus.effective; do printf "%s " "$f"; cat /sys/fs/cgroup/"$f"; done'
}
docker exec task0773-linux-native-20261115 sh -c '/usr/local/bin/python3.12 -V; /usr/local/bin/uv --version; sha256sum /workspace/uv.lock /workspace/pyproject.toml'
Get-FileHash -Algorithm SHA256 uv.lock,pyproject.toml
```

Os três testes pertinentes do native stack passaram numa extração dos bytes da baseline. A execução em checkout Windows mostrou uma divergência de hash por CRLF que foi reproduzida e isolada. `make verify` concluiu os checks Python e parou em `frontend-quality` pela diferença nas versões de Node e pnpm. O resultado é parcial. Consulte `validation.txt`.
