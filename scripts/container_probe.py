"""Inspect the effective Linux release-container isolation. Fail closed."""
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import sysconfig


def runtime_facts():
    import ky_evals

    status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines()
                  if ":" in line)
    installed = Path(ky_evals.__file__).resolve().is_relative_to(
        Path(sysconfig.get_path("purelib")).resolve())
    return dict(
        uid=os.getuid(),
        gid=os.getgid(),
        isolated=bool(sys.flags.isolated),
        cwd=os.getcwd(),
        root_readonly=bool(os.statvfs("/").f_flag & os.ST_RDONLY),
        data_readonly=bool(os.statvfs("/data").f_flag & os.ST_RDONLY),
        interfaces=sorted(line.split(":", 1)[0].strip() for line in
                          Path("/proc/net/dev").read_text().splitlines()[2:] if ":" in line),
        no_new_privileges=status["NoNewPrivs"].strip() == "1",
        effective_caps=int(status["CapEff"].strip(), 16),
        permitted_caps=int(status["CapPrm"].strip(), 16),
        bounding_caps=int(status["CapBnd"].strip(), 16),
        module_installed=installed,
        version=importlib.metadata.version("ky-retrieval-evals"),
    )


def validate_runtime(facts):
    expected = dict(uid=10001, gid=10001, isolated=True, cwd="/data",
                    root_readonly=True, data_readonly=True, interfaces=["lo"],
                    no_new_privileges=True, effective_caps=0, permitted_caps=0,
                    bounding_caps=0, module_installed=True)
    failed = [name for name, value in expected.items() if facts.get(name) != value]
    if not isinstance(facts.get("version"), str) or not facts["version"]:
        failed.append("version")
    if failed:
        raise RuntimeError("Container isolation check failed: " + ", ".join(failed))


def main():
    facts = runtime_facts()
    print(json.dumps(facts, indent=2, sort_keys=True))
    validate_runtime(facts)


if __name__ == "__main__":
    main()
