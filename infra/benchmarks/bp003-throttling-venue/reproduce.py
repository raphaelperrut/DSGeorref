"""Reproduce two bounded, development-only readiness windows on this WSL2 venue."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time


HERE = Path(__file__).resolve().parent
COMPOSE = ('docker', 'compose', '-f', str(HERE / 'compose.readiness.yaml'))
IMAGE = 'ghcr.io/raphaelperrut/dsgeorref-native-stack@sha256:9a74e4712b6943b1f4a16c9920dfb7a4c901fca9936cbf374150bdf01747541d'
PARENT = '/host/bp003-task0772-v210'
VOLUME = 'task0772-readiness_pgdata'
CGROUP_FIELDS = ('memory.max', 'memory.low', 'memory.current', 'memory.events',
                 'memory.swap.max', 'memory.swap.current', 'cpu.max',
                 'cpuset.cpus.effective', 'io.stat', 'io.pressure', 'cpu.pressure')
ALLOCATIONS = {'api': (2147483648, '6-7'), 'postgres': (4294967296, '8-9'),
               'measurement': (2147483648, '6-9'), 'generator': (536870912, '4-5')}
HOST_SAMPLE = r'''
$ErrorActionPreference = 'Stop'
$mem = Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory
$wsl = @(Get-CimInstance Win32_PerfFormattedData_PerfProc_Process | Where-Object Name -eq 'vmmemWSL')
if ($wsl.Count -ne 1) { throw 'WSL resident backing cannot be attributed' }
$os = Get-CimInstance Win32_OperatingSystem
$disk = Get-Partition -DriveLetter C | Get-Disk
$physical = Get-PhysicalDisk | Where-Object FriendlyName -eq $disk.FriendlyName | Select-Object -First 1
$vhdx = Get-Item -LiteralPath "$env:LOCALAPPDATA/Docker/wsl/disk/docker_data.vhdx" -ErrorAction Stop
$hash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData(
    [Text.Encoding]::UTF8.GetBytes($disk.SerialNumber.Trim()))).ToLowerInvariant()
$io = @(Get-CimInstance Win32_PerfRawData_PerfDisk_PhysicalDisk |
    Where-Object Name -Match '(^| )C:' | Select-Object Name,DiskReadBytesPersec,DiskWriteBytesPersec,
    DiskReadsPersec,DiskWritesPersec,AvgDisksecPerRead,AvgDisksecPerRead_Base,
    AvgDisksecPerWrite,AvgDisksecPerWrite_Base,Frequency_PerfTime)
[ordered]@{utc=[DateTime]::UtcNow.ToString('o'); available=$mem.AvailableBytes;
    wsl_resident=$wsl[0].WorkingSet; wsl_pid=$wsl[0].IDProcess;
    os=$os.Caption; build=$os.BuildNumber; vhdx_drive=$vhdx.PSDrive.Name;
    volume_free=(Get-Volume -DriveLetter $vhdx.PSDrive.Name).SizeRemaining;
    disk=$disk.FriendlyName; bus=[string]$disk.BusType; media=[string]$physical.MediaType;
    firmware=$disk.FirmwareVersion; serial_sha256=$hash; io=$io} | ConvertTo-Json -Compress -Depth 4
'''


def run(*command, script=None):
    result = subprocess.run(command, input=script.encode() if script is not None else None,
                            capture_output=True, timeout=90)
    entry = {'command': command, 'exit_code': result.returncode,
             'stdout': result.stdout.decode(errors='replace').strip(),
             'stderr': result.stderr.decode(errors='replace').strip()}
    if script is not None:
        entry['stdin'] = script
    with LOG.open('a', encoding='utf-8') as output:
        output.write(json.dumps(entry) + '\n')
    result.check_returncode()
    return entry['stdout']


def guest(script, *, write=False):
    mode = 'rw' if write else 'ro'
    return run('docker', 'run', '--rm', '-i', '--pull', 'never', '--network', 'none',
               '--user', '0:0', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
               '--cgroupns', 'host', '--cpuset-cpus', '4-5', '--memory', '64m', '--memory-swap', '64m',
               '-v', f'/sys/fs/cgroup:/host:{mode}', '--entrypoint', '/bin/sh', IMAGE, '-se', script=script)


def compose(*command):
    return run(*COMPOSE, *command)


def execute(service, *command):
    return compose('exec', '-T', service, *command)


def configure_parent():
    guest(f'''set -eu
p={PARENT}
mkdir "$p"
trap 'rmdir "$p"' EXIT
cat /host/cpuset.mems.effective > "$p/cpuset.mems"
echo 6-9 > "$p/cpuset.cpus"
echo 8589934592 > "$p/memory.max"
echo 8589934592 > "$p/memory.low"
echo 8589934592 > "$p/memory.min"
echo 0 > "$p/memory.swap.max"
echo '400000 100000' > "$p/cpu.max"
echo '+cpu +cpuset +memory +io' > "$p/cgroup.subtree_control"
test "$(cat "$p/cpuset.cpus.effective")" = 6-9
trap - EXIT
''', write=True)


def sample_host(require_capacity=True):
    host = json.loads(run('pwsh', '-NoProfile', '-Command', HOST_SAMPLE))
    if require_capacity and host['available'] + host['wsl_resident'] < 9126805504:
        raise RuntimeError('Physical backing below 8.5 GiB')
    if host['volume_free'] < 107374182400:
        raise RuntimeError('VHDX backing has less than 100 GiB free')
    if host['bus'] != 'NVMe' and host['media'] != 'SSD':
        raise RuntimeError('VHDX backing is not on local SSD/NVMe')
    return host


def read_fields(path, fields):
    cmd = 'for f in ' + ' '.join(fields) + '; do printf "@@%s\\n" "$f"; cat ' + path + '/"$f"; done'
    return cmd


def parse_fields(raw):
    return {name: value.strip() for name, _, value in
            (section.partition('\n') for section in raw.split('@@')[1:])}


def cgroups():
    result = {}
    for name, (limit, cpus) in ALLOCATIONS.items():
        values = parse_fields(execute(name, 'sh', '-ec', read_fields('/sys/fs/cgroup', CGROUP_FIELDS)))
        assert values['memory.max'] == values['memory.low'] == str(limit), (name, values)
        assert values['cpuset.cpus.effective'] == cpus and values['memory.swap.max'] == '0', (name, values)
        assert values['memory.swap.current'] == '0', (name, values)
        if name != 'measurement':
            assert values['cpu.max'] == '200000 100000', (name, values)
        events = dict(line.split() for line in values['memory.events'].splitlines())
        assert events['oom'] == events['oom_kill'] == '0', (name, events)
        process = execute(name, 'sh', '-ec', 'grep "^Cpus_allowed_list:" /proc/1/status')
        assert process.split()[-1] == cpus, (name, process)
        result[name] = values
    return result


def snapshot(require_capacity=True):
    host = sample_host(require_capacity)
    guest_state = guest('grep "^pswp" /proc/vmstat; grep -E "^MemAvailable:|^SwapFree:" /proc/meminfo; '
                        'cat /proc/pressure/io; grep " sde " /proc/diskstats')
    fields = (*CGROUP_FIELDS, 'memory.min', 'cpuset.cpus.partition', 'cpuset.cpus.exclusive.effective')
    parent = parse_fields(guest('set -eu\n' + read_fields(PARENT, fields)))
    assert parent['memory.max'] == parent['memory.min'] == parent['memory.low'] == '8589934592', parent
    assert parent['cpuset.cpus.effective'] == '6-9' and parent['cpu.max'] == '400000 100000', parent
    assert parent['memory.swap.current'] == parent['memory.swap.max'] == '0', parent
    return {'host': host, 'guest': guest_state, 'parent': parent, 'services': cgroups()}


def wait_listener(service, port):
    for _ in range(20):
        entries = execute(service, 'cat', '/proc/net/tcp').splitlines()[1:]
        listeners = {row.split()[1] for row in entries if row.split()[3] == '0A'}
        found = f'0100007F:{port:04X}'
        if found in listeners:
            assert f'00000000:{port:04X}' not in listeners
            return
        time.sleep(1)
    raise RuntimeError(f'Listener 127.0.0.1:{port} absent in {service}')


def identify_containers():
    identities = {}
    for service in ALLOCATIONS:
        identifier = compose('ps', '-q', service)
        template = ('{{.Image}}|{{.HostConfig.CgroupParent}}|'
                    '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}')
        image, parent, volume = run('docker', 'inspect', '--format', template, identifier).split('|')
        assert parent == ('' if service == 'generator' else Path(PARENT).name), (service, parent)
        if service == 'postgres':
            assert volume == VOLUME, volume
        cgroup_path = f'/host/docker/{identifier}' if service == 'generator' else f'{PARENT}/{identifier}'
        guest(f"grep -q '^[0-9]' {cgroup_path}/cgroup.procs; cat {cgroup_path}/cpuset.cpus.effective")
        identities[service] = {'id': identifier, 'image': image, 'parent': parent, 'volume': volume,
                               'cgroup_path': cgroup_path.removeprefix('/host')}
    return identities


def readiness_window(number):
    pre_start = sample_host()
    compose('up', '-d', 'postgres', 'measurement')
    wait_listener('postgres', 5432)
    if number == 1:
        compose('run', '--rm', '--no-deps', 'mark-database')
    compose('up', '-d', 'api', 'generator')
    wait_listener('api', 8443)
    identities = identify_containers()
    storage = execute('postgres', 'sh', '-ec', 'p=/var/lib/postgresql/data/venue; '
                      'df -PB1 "$p" "$p/pg_wal"; findmnt -T "$p"; '
                      'test "$(findmnt -n -o FSTYPE -T "$p/pg_wal")" = ext4; '
                      'readlink -f "$p/pg_wal"; cat /sys/block/sde/queue/scheduler')
    assert all(int(row.split()[3]) >= 107374182400 for row in storage.splitlines()[1:3]), storage
    before = snapshot()
    probe = json.loads(execute('generator', '/workspace/.venv/bin/python', '-B', '/venue/readiness.py', 'probe'))
    database = json.loads(execute('api', '/workspace/.venv/bin/python', '-B', '/venue/readiness.py', 'database-check'))
    after = snapshot(require_capacity=False)
    def paging(sample):
        return [line for line in sample['guest'].splitlines() if line.startswith('pswp')]
    assert paging(before) == paging(after), (before['guest'], after['guest'])
    return {'number': number, 'pre_start': pre_start, 'containers': identities, 'storage': storage,
            'probe': probe, 'database': database, 'before': before, 'after': after}


def main():
    compose('--profile', 'tools', 'config', '--quiet')
    assert not run('docker', 'ps', '--filter', f'volume={VOLUME}', '--format', '{{.ID}}')
    assert not compose('ps', '-a', '-q'), 'readiness project already exists'
    sample_host()
    configure_parent()
    windows = []
    try:
        compose('run', '--rm', '--no-deps', 'prepare')
        for number in (1, 2):
            windows.append(readiness_window(number))
            OUTPUT.write_text(json.dumps(windows, indent=2), encoding='utf-8')
            compose('down', '--timeout', '20')
        first, second = windows
        assert all(first['containers'][service]['id'] != second['containers'][service]['id']
                   for service in ALLOCATIONS)
        assert first['probe']['certificate_sha256'] == second['probe']['certificate_sha256']
        print('DEVELOPMENT_READINESS_REPRODUCED')
    finally:
        compose('down', '--timeout', '20')
        guest(f'rmdir {PARENT}', write=True)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with Python assertions enabled')
    OUTPUT = Path(sys.argv[1]).resolve()
    LOG = OUTPUT.with_suffix('.commands.jsonl')
    with LOG.open('x', encoding='utf-8'):
        pass
    main()
