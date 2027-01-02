"""The LEIA-ME.txt of a delivered lot (EPIC-101, asked by the Owner on 23/12/2026): what the
files are, what they were made from, how, how good they are and under which licences, in plain
Portuguese for whoever receives them.

Only says what the reports say. What the system cannot know (title, custody, dates, credits)
comes from the operator, and is told as not informed when nobody gave it. The licence of the
terrain model reaches the orthophotos, so it is said before the list of credits. No absolute
accuracy is ever stated: nothing here was measured on the ground.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from dsgeorref.contexts.result_reporting.domain.lot.sections import (
    VERDICTS,
    mosaic_lines,
    report_lines,
    wrapped,
)

NEIGHBOURS = "fotos vizinhas do lote"  # the reference of a photo placed by the ones beside it
MATCHERS = {
    "loftr": "LoFTR (Sun e outros, CVPR 2021)",
    "disk-lightglue": "DISK + LightGlue",
}
PROGRAMS = {
    "opencv": ("OpenCV", "Apache-2.0"),
    "numpy": ("NumPy", "BSD-3-Clause"),
    "rasterio": ("Rasterio", "BSD-3-Clause"),
    "gdal": ("GDAL", "MIT"),
    "proj": ("PROJ", "MIT"),
    "pyproj": ("pyproj", "MIT"),
    "onnxruntime": ("ONNX Runtime", "MIT"),
}
UNKNOWN = "não informado"
FILES = (
    ("georreferenciadas", "as imagens: <foto>_georref_epsg_4674.tif, e a máscara de cada"),
    ("", "uma (.validity.tif: 255 = foto, 0 = fora da foto); MI_*.pdf é a"),
    ("", "etiqueta para imprimir e colar na caixa das fotografias"),
    ("sem-georreferencia", "uma ficha por foto que não deu: o motivo e com o que ela foi"),
    ("", "comparada"),
    ("relatorios", "por foto: o que foi gerado, com o SHA-256; a qualidade e o"),
    ("", "veredito do SGV; as entradas, versões e perfis; a grade"),
    ("pontos", "os pontos de controle, usados e descartados; o .gpkg e o"),
    ("", ".points abrem no QGIS, no Georreferenciador"),
    ("fotos.csv", "todas as fotos do lote: o arquivo de cada uma, a foto original"),
    ("", "de onde veio, os endereços das duas e a qualidade"),
    ("fotos.json", "o mesmo, para outro programa ler"),
    ("recusadas/", "as que uma pessoa recusou na revisão, se houve"),
    ("revisao.json", "o que foi decidido na revisão, por quem e quando, se houve"),
    ("fotos.geojson", "a área de cada foto, para abrir num mapa"),
    ("contorno.geojson", "o contorno de todas juntas e as folhas MI que ele toca"),
    ("resultados.html", "este resumo como página, para abrir no navegador"),
    ("mapa-de-calor.html", "onde cada foto encaixou pior e onde foi esticada, se foi medido"),
    ("LICENCAS.txt", "de quem é cada dado usado"),
)


@dataclass(frozen=True)
class Delivered:
    """A photo as delivered; a figure nobody measured is None."""

    name: str
    verdict: str
    orthophoto: bool
    extent: tuple[float, float, float, float]  # west, south, east, north, in degrees
    pixel_m: float
    inliers: int
    p50_m: float
    p95_m: float
    points: int | None
    relief_m: float | None
    camera_px: float | None
    neighbours_m: float | None
    reference: str
    matcher: str | None
    inlier_ratio: float | None = None
    stretch_pct: float | None = None  # the largest, of its sign (EPIC-038, ADR-094)
    worst_m: float | None = None  # of the part that fits worst
    unmeasured_pct: float | None = None  # of the photo, with no point near
    warped: bool | None = None  # out of what the SGV accepts for the shape

    @property
    def longitude(self) -> float:
        return (self.extent[0] + self.extent[2]) / 2

    @property
    def latitude(self) -> float:
        return (self.extent[1] + self.extent[3]) / 2


@dataclass(frozen=True)
class Lot:
    lot_id: str
    processed: str  # dd/mm/yyyy
    photos: Sequence[Delivered]
    missing: Sequence[str]  # photos of the lot with no file here
    crs: Sequence[str]
    references: Sequence[Mapping[str, Any]]  # name, provider, acquired, gsd_m, credit, license
    terrain: Sequence[Mapping[str, Any]]  # name, license, attribution
    packs: Sequence[Mapping[str, Any]]  # name, license, source
    programs: Mapping[str, str]
    neighbours: Mapping[str, Any] | None  # median_m, worst_pair_m
    told: Mapping[str, Any] = field(default_factory=dict)  # by the operator
    located: Mapping[str, Any] | None = None  # sheets, points: when the system found the area
    mosaic: Mapping[str, Any] | None = None  # parts, links, alone: how the photos tie together
    history: Sequence[Mapping[str, Any]] = ()  # the reports of the lot, this one the last


def _number(value: float | None, places: int = 0) -> str:
    return "-" if value is None else f"{value:.{places}f}".replace(".", ",")


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    widths = [max(len(r[k]) for r in (header, *rows)) for k in range(len(header))]
    lines = []
    for row in (header, *rows):
        cells = [row[0].ljust(widths[0])]
        cells += [cell.rjust(width) for cell, width in zip(row[1:], widths[1:], strict=True)]
        lines.append("   ".join(cells).rstrip())
    return lines


def _what(lot: Lot) -> list[str]:
    count = len(lot.photos)
    ortho = sum(p.orthophoto for p in lot.photos)
    doubtful = [p.name for p in lot.photos if p.verdict != "accepted"]
    lines = [
        "1. O QUE SÃO ESTES ARQUIVOS",
        "",
        *wrapped(
            f"Fotografias aéreas históricas georreferenciadas pelo DSGeorref: {count}. "
            f"Ortofotos, com o relevo corrigido por um modelo de terreno: {ortho}. Ajustadas só "
            f"por homografia, sem essa correção: {count - ortho}."
        ),
        "",
        *wrapped(
            "O SGV, o verificador que aceita ou rejeita cada foto, aceitou "
            f"{count - len(doubtful)} de {count}."
            + (f" Confira antes de usar: {', '.join(doubtful)}." if doubtful else "")
        ),
    ]
    if lot.missing:
        lines += ["", *wrapped(f"Fotos do lote sem arquivo aqui: {', '.join(lot.missing)}.")]
    return lines + report_lines(lot.history)


def _files(lot: Lot) -> list[str]:
    pixels = [p.pixel_m for p in lot.photos]
    return [
        "2. ARQUIVOS DESTA PASTA",
        "",
        *(f"{name.ljust(20)}{what}" for name, what in FILES),
        "",
        f"Sistemas de referência .. {', '.join(lot.crs)}",
        f"Pixel ................... de {_number(min(pixels), 2)} a {_number(max(pixels), 2)} m",
        "",
        "O pixel é a resolução da imagem, não a exatidão da posição (ver a seção 5).",
    ]


def _inputs(lot: Lot) -> list[str]:
    dates = lot.told.get("datas") or {}
    rows = [
        [p.name, str(dates.get(p.name, UNKNOWN)), _number(p.latitude, 4), _number(p.longitude, 4),
         _number(p.pixel_m, 2)]
        for p in lot.photos
    ]  # fmt: skip
    lines = [
        "3. IMAGENS E DADOS DE ENTRADA",
        "",
        "Fotografias (centro aproximado em graus decimais):",
        "",
        *_table(["Foto", "Data", "Latitude", "Longitude", "Pixel (m)"], rows),
        "",
        "Imagens de referência, que deram a posição:",
        "",
    ]
    for ref in lot.references:
        used = sum(p.reference == ref["name"] for p in lot.photos)
        when = ref["acquired"] or "data não registrada"
        text = f"{ref['name']}: {ref['provider']}; {when}; {_number(ref['gsd_m'], 0)} m"
        lines += wrapped(f"{text}; fotos: {used}.", "- ")
    if lot.terrain:
        lines += ["", "Modelo digital de terreno, que corrigiu o relevo das ortofotos:", ""]
        lines += [f"- {t['name']}" for t in lot.terrain]
    return lines


def matchers(lot: Lot) -> str:
    used = sorted({p.matcher for p in lot.photos if p.matcher})
    return " e ".join(MATCHERS.get(m, m) for m in used) or "o casador clássico (SIFT)"


def _method(lot: Lot) -> list[str]:
    steps = []
    if lot.located is not None:
        steps.append(
            "Busca da área: o lote foi comparado com as folhas MI 1:100.000 do Brasil. Ele cai "
            f"em: MI {', '.join(lot.located['sheets'])}. O melhor mosaico teve "
            f"{lot.located['points']} pontos coerentes."
        )
    steps += [
        f"Casamento: pontos correspondentes entre a foto e a referência, com {matchers(lot)}.",
        "Separação dos pontos: um estimador robusto (USAC-MAGSAC, OpenCV) separou os pontos "
        "bons dos ruins e estimou uma homografia.",
        "Verificação: o SGV conferiu quantidade, distribuição e erro dos pontos e a "
        "deformação da imagem. Só ele aceita uma foto.",
    ]
    beside = sum(p.reference == NEIGHBOURS for p in lot.photos)
    if beside:
        steps.append(
            f"Vizinhas: {beside} foto(s) sem apoio nas imagens de satélite foram casadas com as "
            "fotos ao lado, já georreferenciadas, pelo casador clássico (SIFT). O erro da "
            "vizinha passa para elas."
        )
    if any(p.orthophoto for p in lot.photos):
        steps.append(
            "Ortorretificação: a posição e a inclinação da câmera foram calculadas com os "
            "pontos bons e o modelo de terreno, e a foto foi projetada sobre o terreno."
        )
    if lot.neighbours is not None:
        steps.append("Conferência: as fotos vizinhas foram comparadas nas áreas em comum.")
    lines = ["4. COMO FORAM FEITAS", ""]
    for k, step in enumerate(steps, 1):
        lines += wrapped(step, f"{k}. ")
    if any(p.matcher for p in lot.photos):
        lines += ["", *wrapped(
            "A IA compara imagens e indica pontos correspondentes. Não gera, retoca nem altera "
            "o conteúdo das fotos: os pixels vêm da digitalização, reposicionados e reamostrados."
        )]  # fmt: skip
    return lines


def _quality(lot: Lot) -> list[str]:
    header = ["Foto", "Bons", "GCPs", "Mediana", "P95", "Relevo", "Câmera", "Vizinhas", "SGV"]
    rows = [
        [p.name, str(p.inliers), "-" if p.points is None else str(p.points), _number(p.p50_m),
         _number(p.p95_m), _number(p.relief_m), _number(p.camera_px, 1),
         _number(p.neighbours_m), VERDICTS.get(p.verdict, p.verdict)]
        for p in lot.photos
    ]  # fmt: skip
    lines = [
        "5. QUALIDADE",
        "",
        "Bons ....... pontos coerentes com a homografia",
        'GCPs ....... pontos de controle usados, na pasta "pontos"',
        "Mediana e P95: distância, em metros, entre a posição calculada pela homografia e a da",
        "             referência, nos pontos bons, antes da correção do relevo",
        "Relevo ..... desnível do terreno na foto, em metros",
        "Câmera ..... erro mediano dos pontos na ortorretificação, em pixels da foto",
        "Vizinhas ... desencontro com as fotos vizinhas, em metros",
        "",
        *_table(header, rows),
        "",
    ]
    if lot.neighbours is not None:
        lines += wrapped(
            f"Encaixe entre vizinhas: mediana de {_number(lot.neighbours['median_m'])} m; o "
            f"pior par tem {_number(lot.neighbours['worst_pair_m'])} m. Isso mostra que as "
            "fotos concordam entre si, mas não revela um deslocamento comum a todas.",
            "- ",
        )
    lines += mosaic_lines(lot.mosaic)
    if len({p.reference for p in lot.photos}) == 1 and len(lot.photos) > 1:
        lines += wrapped(
            "Todas as fotos dependem de uma única imagem de referência: um erro de posição "
            "dela passaria para todas.",
            "- ",
        )
    return lines + wrapped(
        "São medidas RELATIVAS às imagens usadas e otimistas, porque os pontos mais distantes já "
        "tinham sido descartados. Não houve ponto de campo (GNSS): nenhuma acurácia absoluta é "
        "declarada e não há enquadramento no PEC-PCD.",
        "- ",
    )


def _licences(lot: Lot) -> list[str]:
    lines = ["6. LICENÇAS E CRÉDITOS", ""]
    for terrain in lot.terrain:
        lines += wrapped(
            f"ATENÇÃO: as ortofotos usam {terrain['name']}, com licença {terrain['license']}. O "
            "DSGeorref aplica essa licença às ortofotos: leia as condições antes de distribuir."
        )
        if "NC" in str(terrain["license"]).split("-"):
            lines += wrapped("Essa licença não permite uso comercial.")
        lines.append("")
    custody = lot.told.get("custodia") or UNKNOWN
    lines += ["Dados", *wrapped(f"Fotografias: custódia: {custody}. Crédito: "
              f"{lot.told.get('credito') or UNKNOWN}. Licença: "
              f"{lot.told.get('licenca') or UNKNOWN}.", "- ")]  # fmt: skip
    credits = [f"{r['provider']}: {r['license']}. Crédito: {r['credit']}." for r in lot.references]
    for credit in dict.fromkeys(credits):  # two scenes of a source: one credit
        lines += wrapped(credit, "- ")
    for terrain in lot.terrain:
        text = f"{terrain['name']}: {terrain['license']}. Crédito: {terrain['attribution']}."
        lines += wrapped(text, "- ")
    if lot.packs:
        lines += ["", "Inteligência artificial"]
        for pack in lot.packs:
            lines += wrapped(f"{pack['name']}: {pack['license']}. {pack['source']}", "- ")
    lines += ["", "Programas", "- DSGeorref: AGPL-3.0-or-later."]
    for key, (name, license_) in PROGRAMS.items():
        if key in lot.programs:
            lines.append(f"- {name} {lot.programs[key]}: {license_}.")
    return [*lines, "", *wrapped(
        "As licenças dos programas não se aplicam às imagens geradas. Para elas, valem as "
        "condições das fotografias de origem, a do modelo de terreno e os créditos acima."
    )]  # fmt: skip


def text(lot: Lot) -> str:
    """The whole file."""
    title = str(lot.told.get("titulo") or lot.lot_id).upper()
    lines = [
        f"GEORREFERENCIAMENTO - {title}",
        "DSGeorref",
        f"Processado em {lot.processed}",
        "=" * 62,
    ]
    for section in (_what, _files, _inputs, _method, _quality, _licences):
        lines += ["", "", *section(lot)] if section is not _what else ["", *section(lot)]
    notes = [str(n) for n in lot.told.get("observacoes") or ()]
    lines += ["", "", "7. OBSERVAÇÕES", ""]
    for note in notes:
        lines += wrapped(note, "- ")
    lines += wrapped(
        "As fotos não tiveram as cores igualadas entre si, e as anotações originais foram "
        "mantidas. Para conferir se um arquivo está íntegro, compare o SHA-256 dele com o do "
        ".render.json.",
        "- ",
    )
    return "\n".join(lines) + "\n"


def licences(lot: Lot) -> bytes:
    """Only the licences and credits, as a file that goes with every package."""
    title = str(lot.told.get("titulo") or lot.lot_id).upper()
    lines = [f"LICENÇAS E CRÉDITOS - {title}", "=" * 62, "", *_licences(lot)[2:]]
    return b"\xef\xbb\xbf" + ("\r\n".join(lines) + "\r\n").encode("utf-8")
