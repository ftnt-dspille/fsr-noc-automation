"""Build content/chapter-08c-fortisase-policy/fortisase-address-to-policy.json from its YAML source.

    FSRPB_INSTANCE=<pyfsr instance> python3 scripts/playbooks/build_fortisase_address_to_policy.py

Needs fsrpb on PATH (fsr-playbook-framework, at or after the commit that completes trigger input fields).

The compiler fills each connector step's `config` with the default configuration ID of the last box it warmed a
catalog for. That ID exists only on that box, so a download carrying it points every step at a configuration the
reader's box does not have. This build clears them: an empty `config` runs the step on the connector's default
configuration on whatever box imports the file.
"""
import json
import os
import pathlib
import subprocess

here = pathlib.Path(__file__).resolve().parent
out = here.parent.parent / "content" / "chapter-08c-fortisase-policy" / "fortisase-address-to-policy.json"
cmd = ["fsrpb", "compile", str(here / "fortisase-address-to-policy.yaml"), "-o", str(out)]
if os.environ.get("FSRPB_INSTANCE"):  # the offline catalog has no FortiSASE connector; compile against a box that has it
    cmd += ["--instance", os.environ["FSRPB_INSTANCE"]]
subprocess.run(cmd, check=True)

def clear(node):
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "config" and isinstance(v, str):
                node[k] = ""
            else:
                clear(v)
    elif isinstance(node, list):
        for v in node:
            clear(v)

data = json.loads(out.read_text())
clear(data)
out.write_text(json.dumps(data, indent=2) + "\n")
print(f"wrote {out.name}: connector steps use the importing box's default configuration")
