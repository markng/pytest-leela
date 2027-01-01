"""Extract PyMutBench labels for fixed-source edits. No fuzzy matching."""

import gzip
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

from pymutbench.artifacts import Artifact, artifact_id
from pymutbench.metrics import _attributed_red, _in_noise, _Prefix
from pymutbench.report import purity
from pymutbench.scope import changed_lines

DATA = Path(__file__).parent / "data"
TOOL = "pytest-leela"


def read(path):
    return (
        [json.loads(l) for l in path.read_text().splitlines()] if path.exists() else []
    )


def digest(v):
    return hashlib.sha256(json.dumps(v).encode()).hexdigest()


def export(out, results, generated):
    tests = purity()
    for summary in read(results / "bugs.jsonl"):
        subject = summary["subject"]
        bug = subject + "@" + summary["commit"][:12]
        folder = out / "gen" / subject / summary["commit"][:12]
        meta, *verdicts = read(folder / "oracle.jsonl")
        assert meta["baseline_finished"] and meta["origin_ok"]
        verdicts = {v["aid"]: v for v in verdicts if "aid" in v}
        confirmations = {
            v["aid"]: v for v in read(folder / "oracle.confirm.jsonl") if "aid" in v
        }
        supplement = DATA / "supplement" / (bug + ".json")
        fresh = set()
        if generated and supplement.exists():
            extra = json.loads(supplement.read_text())
            assert meta["expected_tests"] == extra["tests"]
            for v in extra["first"]:
                assert verdicts[v["aid"]]["status"] == "gated_out"
                verdicts[v["aid"]] = v
                fresh.add(v["aid"])
            confirmations.update({v["aid"]: v for v in extra["second"]})
        record = json.loads((folder / "bug.json").read_text())
        fault_tests = tests[bug] & set(record["t_fix"]) & set(meta["t_fix"])
        assert fault_tests
        prefix = _Prefix(folder)
        union = {r["aid"]: r for r in read(folder / "union.jsonl")}
        fix = json.loads((folder / "fix.json").read_text())
        scope = json.loads((folder / "scope.json").read_text())
        flags = {}
        for aid, v in verdicts.items():
            second = confirmations.get(aid, {})
            if (
                v["status"] == "survived"
                and v.get("witness")
                and second.get("status") == "survived"
                and second.get("witness")
                and _attributed_red(v) & _attributed_red(second) & fault_tests
            ):
                flags[aid] = True
        old = generated is None
        if old:
            inputs = [
                (
                    r["origins"][0]["native_id"],
                    r["origins"][0]["operator"],
                    r["aid"],
                    None,
                )
                for r in read(folder / (TOOL + ".jsonl"))
            ]
            ledger = json.loads((folder / (TOOL + ".ledger.json")).read_text())
        else:
            generated_bug = json.loads((generated / (bug + ".json")).read_text())
            inputs = generated_bug["rows"]
            ledger = generated_bug["ledger"]
        rows = []
        excluded = []
        for native, operator, aid, signature in sorted(inputs, key=lambda r: int(r[0])):
            v = verdicts.get(aid)
            if v is None:
                rows.append(
                    {
                        "index": int(native),
                        "aid": aid,
                        "operator": operator,
                        "status": "unjudged",
                        "id": signature,
                    }
                )
                continue
            # normalize() computed the edit ID directly from new mutant bytes.
            # Some historical verdicts outlive their generation union entry.
            artifact = union.get(aid, {"path": v["path"], "aid": aid})
            if _in_noise(artifact, verdicts, summary["noise_regions"]):
                excluded.append(int(native))
                continue
            path = v["path"]
            file = fix["files"][path]
            original = file["fixed"]
            if aid in union:
                assert (
                    artifact_id(
                        path, Artifact.from_json(artifact).apply(original.encode())
                    )
                    == aid
                )
            line = v["lines"][0]
            region = next(r for r in scope[path] if r[0] <= line <= r[1])
            identity = signature
            if not identity:
                body = "\n".join(original.splitlines()[region[0] - 1 : region[1]])
                edit = artifact["edit"]
                offset = (
                    edit["start"]
                    - len("\n".join(original.splitlines()[: region[0] - 1]).encode())
                    - int(region[0] > 1)
                )
                identity = digest(
                    [
                        path,
                        region[3],
                        body,
                        offset,
                        edit["end"] - edit["start"],
                        edit["replacement"],
                    ]
                )
            witness = aid in flags
            pre = None
            if old and witness:
                pre = prefix.state(TOOL, aid, prefix.record["witnesses"][aid]["class"])
            rows.append(
                {
                    "index": int(native),
                    "id": identity,
                    **({"oracle_only": True} if aid not in union else {}),
                    "aid": aid,
                    "operator": operator,
                    "path": path,
                    "scope": region[3],
                    "line": line,
                    "coverage": v.get("covering"),
                    "changed": line in changed_lines(file.get("diff_u0", "")),
                    "local": aid in fresh,
                    "status": v["status"],
                    "reason": v.get("reason"),
                    "seconds": v["seconds"],
                    "witness": witness,
                    "pre": pre,
                }
            )
        assert len({r["index"] for r in rows}) == len(rows)
        if old:
            official = summary["tools"][TOOL]
            assert len(rows) == official["emitted"], bug
            for key, pred in [
                ("survivors", lambda r: r["status"] == "survived"),
                ("witnesses", lambda r: r["witness"]),
                ("prefix_witnesses", lambda r: r["pre"] == "yes"),
            ]:
                assert len({r["aid"] for r in rows if pred(r)}) == official[key], (
                    bug,
                    key,
                )
        yield {
            "bug": bug,
            "project": subject,
            "date": datetime.fromisoformat(summary["committer_date"]).timestamp(),
            "baseline_red": len(meta["baseline_red"]),
            "generation": None if old else generated_bug["seconds"],
            "baseline": meta["baseline_wall"],
            "fingerprint": meta["fingerprint"],
            "rows": rows,
            "noise": excluded,
            "emitted": ledger["emitted"],
            "lost": ledger["unmaterializable_in_scope"],
            "in_scope": ledger["in_scope"],
        }


def save(name, items):
    DATA.mkdir(exist_ok=True)
    payload = "".join(json.dumps(item, separators=(",", ":")) + "\n" for item in items)
    (DATA / (name + ".jsonl.gz")).write_bytes(gzip.compress(payload.encode(), mtime=0))


if __name__ == "__main__":
    generated = Path(sys.argv[3]) if len(sys.argv) > 3 else None
    save(
        "current" if generated else "published",
        export(Path(sys.argv[1]), Path(sys.argv[2]), generated),
    )
