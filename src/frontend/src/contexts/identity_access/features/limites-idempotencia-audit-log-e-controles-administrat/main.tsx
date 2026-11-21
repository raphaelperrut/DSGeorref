import { mountAdminControls } from "./index";
const container = document.getElementById("root");
if (!container) throw new Error("Admin controls root missing");
mountAdminControls(container);
