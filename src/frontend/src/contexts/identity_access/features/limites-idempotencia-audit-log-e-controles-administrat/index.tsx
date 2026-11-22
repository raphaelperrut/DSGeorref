import { mountFrontendShell } from "../../../operator_experience/contracts/frontend-shell";
import { AdminControlsSurface } from "./surface";

export { AdminControlsSurface } from "./surface";
export function mountAdminControls(container: Element): () => void {
  return mountFrontendShell(container, { children: <AdminControlsSurface /> });
}
