import { t } from "../../../operator_experience/contracts/frontend-shell/screens";

/** What the system asks of the photos, the same in a project and in a lot. */
export const DECADES = Array.from({ length: 11 }, (_, k) => String(1920 + k * 10)).map(decade => [decade, decade] as const);
export const TYPES = () => [["ast10", t("type.ast10")], ["other", t("type.other")]] as const;
export const goodGsd = (metres: number) => metres >= 0.05 && metres <= 50;
