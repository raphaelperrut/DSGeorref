import { language, t } from "../../../operator_experience/contracts/frontend-shell/screens";
import type { LotPhotoOrigin, OriginLink } from "../../../operator_experience/contracts/openapi/generated";

const MODELS: Record<string, string> = { "disk-lightglue": "DISK + LightGlue", loftr: "LoFTR" };
const code = (link: OriginLink) => `SHA-256 ${link.sha256.slice(0, 12)}…`;
const when = (text: string) => new Date(text).toLocaleString(language, { dateStyle: "short", timeStyle: "short" });
const said = (link: OriginLink) => [link.name, link.license && t("origin.licence", { name: link.license }), code(link)].filter(Boolean).join(", ");

/** What a GeoTIFF was made from, in the words of who reads; the whole codes are in its records. */
export function originOf(origin: LotPhotoOrigin): [string, string][] {
  const { links, matching, madeAt, program } = origin;
  const of = (role: string) => [...new Set(links.filter(link => link.role === role).map(said))].join("; ");
  const profiles = links.filter(link => link.role.endsWith("_profile"));
  const by = matching && [t("origin.by", { name: MODELS[matching.by] ?? (matching.by === "dsgeorref-classico" ? t("origin.classic") : matching.by), version: matching.version }),
    matching.device && t(matching.device === "cpu" ? "origin.cpu" : "origin.card"), when(matching.at)].filter(Boolean).join(", ");
  return ([
    [t("origin.photo"), of("target")],
    [t("origin.scene"), of("reference")],
    [t("origin.terrain"), of("dem_tile")],
    [t("origin.matching"), by],
    [t("origin.profiles"), [...new Set(profiles.map(link => `${link.name} ${link.version ?? ""}`.trim()))].join(", ")],
    [t("origin.made"), when(madeAt)],
    [t("origin.program"), program?.slice(0, 10)],
  ] as [string, string | null | undefined][]).filter((row): row is [string, string] => Boolean(row[1]));
}
