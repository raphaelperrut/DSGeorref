"""`dsgeorref ops server-import FOLDER LOT --project NAME --name NAME --photos DIR` (ADR-091): a lot
made outside the server appears in it. FOLDER is the installation; LOT, the folder of the lot."""

from importlib import import_module
from pathlib import Path
from typing import IO, Any

from .language import Messages

IMPORTING = "dsgeorref.contexts.release_installation.adapters.server.importing"
INSTALLING = "dsgeorref.contexts.release_installation.adapters.server.installing"


def import_arguments(leaf: Any, m: Any) -> None:
    leaf.add_argument("lot", help=m("arg.import_lot"))
    leaf.add_argument("--project", required=True, help=m("arg.import_project"))
    leaf.add_argument("--name", required=True, help=m("arg.import_name"))
    leaf.add_argument("--photos", required=True, help=m("arg.import_photos"))
    leaf.add_argument("--cascade", default="cascata", help=m("arg.import_cascade"))
    leaf.add_argument("--gsd-m", type=float, help=m("arg.import_gsd"))
    leaf.add_argument("--decade", type=int, help=m("arg.import_decade"))
    leaf.add_argument("--photo-type", choices=("ast10", "other"), help=m("arg.import_type"))
    leaf.add_argument("--camera", type=Path, help=m("arg.import_camera"))


def bring(folder: Path, args: Any, err: IO[str]) -> None:
    config, _secrets = import_module(INSTALLING).installed(folder)
    args.language = config.language  # a refusal speaks it too
    m = Messages(config.language)
    told = import_module(IMPORTING).bring(
        folder, vars(args), lambda step: print("  " + m(f"server.import_{step}"), file=err)
    )
    if told["camera"] is None:
        print(m("server.import_no_camera"), file=err)
    done = {"delivered": told["delivered"], "review": told["to_review"]}
    print(m("server.imported", address=told["address"], **done), file=err)
