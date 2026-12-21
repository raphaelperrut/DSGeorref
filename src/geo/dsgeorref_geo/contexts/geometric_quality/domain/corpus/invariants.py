"""Cross-record invariants of a corpus manifest (EPIC-021, ADR-053, REQ-SCP-001).

The JSON Schema checks shapes; these check what a schema cannot: every reference
resolves, positives carry ground truth and negatives never do, strata use declared
values (the decade is data, never a constant here), and the split is leak-free — all
targets of one leakage group (a flight line, an area) sit in one partition only, so a
model is never validated on a neighbour of what it was tuned on. `violations` lists
every problem; `validate` fails closed on the first non-empty list.
"""

import re
from collections import Counter
from collections.abc import Iterable

from .records import CorpusError, Manifest, Pair

HEX64 = re.compile(r"^[a-f0-9]{64}$")
EPSG = re.compile(r"^EPSG:[0-9]{4,6}$")
UNSAFE_PATH = re.compile(r"(^[/\\])|(^[A-Za-z]:)|((^|[/\\])\.\.([/\\]|$))")
KINDS = {"historical_aerial", "historical_index", "reference_satellite"}
KINDS |= {"alternative_historical_satellite"}


def _duplicates(label: str, ids: Iterable[str]) -> list[str]:
    return [f"{label} duplicado: {key}" for key, n in Counter(ids).items() if n > 1]


def _files(manifest: Manifest) -> list[str]:
    out: list[str] = []
    entries = [(a.asset_id, a.path, a.sha256) for a in manifest.assets]
    entries += [(g.gcp_set_id, g.path, g.sha256) for g in manifest.gcp_sets]
    for key, path, sha in entries:
        if UNSAFE_PATH.search(path):
            out.append(f"{key}: caminho deve ser relativo à raiz do corpus: {path}")
        if not HEX64.match(sha):
            out.append(f"{key}: sha256 inválido")
    out += _duplicates("caminho", (path for _key, path, _sha in entries))
    return out


def _sources(manifest: Manifest) -> list[str]:
    out = _duplicates("source", (s.source_id for s in manifest.sources))
    known = {s.source_id for s in manifest.sources}
    for source in manifest.sources:
        if source.kind not in KINDS:
            out.append(f"source {source.source_id}: kind desconhecido {source.kind}")
        if not source.license.strip() or not source.owner.strip():
            out.append(f"source {source.source_id}: licença e titular devem ser declarados")
    for asset in manifest.assets:
        if asset.source_id not in known:
            out.append(f"asset {asset.asset_id}: source inexistente {asset.source_id}")
        if asset.decade not in manifest.strata.get("decade", ()):
            out.append(f"asset {asset.asset_id}: década {asset.decade} não declarada nos estratos")
    return out


def _gcp(manifest: Manifest, pair_id: str, gcp_id: str | None, ends: tuple[str, str]) -> list[str]:
    match = [g for g in manifest.gcp_sets if g.gcp_set_id == gcp_id]
    if not match:
        return [f"pair {pair_id}: positivo sem gabarito"]
    if (match[0].target_asset_id, match[0].reference_asset_id) != ends:
        return [f"pair {pair_id}: gabarito {gcp_id} é de outro par"]
    return []


def _strata(manifest: Manifest, pair_id: str, strata: dict[str, str | int]) -> list[str]:
    out = []
    for key, value in strata.items():
        if value not in manifest.strata.get(key, ()):
            out.append(f"pair {pair_id}: estrato {key}={value} não declarado")
    return out


def _pair(manifest: Manifest, roles: dict[str, tuple[str, int]], pair: Pair) -> list[str]:
    out = []
    ends = (pair.target_asset_id, pair.reference_asset_id)
    target, reference = roles.get(ends[0], ("", 0)), roles.get(ends[1], ("", 0))
    if target[0] != "target" or reference[0] != "reference":
        out.append(f"pair {pair.pair_id}: alvo e referência devem existir com os papéis certos")
    elif pair.strata.get("decade") != target[1]:
        out.append(f"pair {pair.pair_id}: estrato de década difere da década do alvo")
    if pair.kind == "positive":
        if not (_operational(manifest) and pair.gcp_set_id is None):
            out += _gcp(manifest, pair.pair_id, pair.gcp_set_id, ends)
    elif pair.kind != "negative" or pair.negative_class not in ("easy", "hard"):
        out.append(f"pair {pair.pair_id}: negativo precisa de classe easy ou hard")
    elif pair.gcp_set_id is not None:
        out.append(f"pair {pair.pair_id}: negativo não pode ter gabarito")
    return out + _strata(manifest, pair.pair_id, dict(pair.strata))


def _pairs(manifest: Manifest) -> list[str]:
    out = _duplicates("pair", (p.pair_id for p in manifest.pairs))
    out += _duplicates("gcp_set", (g.gcp_set_id for g in manifest.gcp_sets))
    roles = {a.asset_id: (a.role, a.decade) for a in manifest.assets}
    for pair in manifest.pairs:
        out += _pair(manifest, roles, pair)
    if not _operational(manifest) and not any(p.kind == "negative" for p in manifest.pairs):
        out.append("o corpus precisa de pelo menos um par negativo")
    return out


def _operational(manifest: Manifest) -> bool:
    """1.2.0: an operational lot (photos to deliver, not a benchmark) needs no ground truth,
    no negative and no positive in every split."""
    return manifest.purpose == "operational"


def _positives_per_split(manifest: Manifest, split_of: dict[str, str]) -> list[str]:
    if _operational(manifest):
        return []
    seen = {split_of.get(p.target_asset_id) for p in manifest.pairs if p.kind == "positive"}
    return [f"partição {s.name} sem par positivo" for s in manifest.splits if s.name not in seen]


def _splits(manifest: Manifest) -> list[str]:
    groups = [g for s in manifest.splits for g in s.leakage_groups]
    out = _duplicates("leakage_group em mais de uma partição", groups)
    where = {g: s.name for s in manifest.splits for g in s.leakage_groups}
    group = {a.asset_id: a.leakage_group for a in manifest.assets if a.role == "target"}
    for asset_id, key in group.items():
        if key is None or key not in where:
            out.append(f"asset {asset_id}: alvo sem leakage_group atribuído a uma partição")
    unused = set(where) - set(group.values())
    out += [f"leakage_group {key} não tem alvo" for key in sorted(unused)]
    split_of = {asset_id: where[key] for asset_id, key in group.items() if key in where}
    return out + _positives_per_split(manifest, split_of)


def _overlap(
    a: tuple[str, float, float, float, float], b: tuple[str, float, float, float, float]
) -> bool:
    return a[0] == b[0] and a[1] < b[3] and b[1] < a[3] and a[2] < b[4] and b[2] < a[4]


def _box(window: tuple[str, float, float, float, float]) -> bool:
    crs, x0, y0, x1, y1 = window
    return bool(EPSG.match(crs)) and x0 < x1 and y0 < y1


def _bad_windows(manifest: Manifest) -> list[str]:
    """A window must be a real box in a declared EPSG CRS."""
    return [
        f"pair {p.pair_id}: reference_window inválida"
        for p in manifest.pairs
        if p.window is not None and not _box(p.window)
    ]


def _negative_windows(manifest: Manifest) -> list[str]:
    """A negative on the same reference as a positive of the same target must look
    elsewhere: both need windows and the negative's may not touch the positive's."""
    out = []
    positives = {
        (p.target_asset_id, p.reference_asset_id): p for p in manifest.pairs if p.kind == "positive"
    }
    for neg in (p for p in manifest.pairs if p.kind == "negative"):
        pos = positives.get((neg.target_asset_id, neg.reference_asset_id))
        if pos is None:
            continue
        if neg.window is None or pos.window is None:
            out.append(
                f"pair {neg.pair_id}: negativo na referência do positivo exige janelas nos dois"
            )
        elif _overlap(neg.window, pos.window):
            out.append(f"pair {neg.pair_id}: janela do negativo toca a do positivo {pos.pair_id}")
    return out


def violations(manifest: Manifest) -> list[str]:
    found = _duplicates("asset", (a.asset_id for a in manifest.assets))
    for check in (_files, _sources, _pairs, _splits, _bad_windows, _negative_windows):
        found += check(manifest)
    return found


def validate(manifest: Manifest) -> Manifest:
    found = violations(manifest)
    if found:
        raise CorpusError("; ".join(found))
    return manifest
