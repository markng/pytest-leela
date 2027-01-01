from pathlib import Path
import fcntl, json, os, selectors, subprocess, sys, tempfile, time
HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
with tempfile.TemporaryDirectory() as d:
    r=Path(d); e=r/"events"; e.mkdir(); run="1"*32; events=e/(run+".jsonl"); status=e/"status.jsonl"
    (r/"subject.py").write_text("def blocks(n):\n    return n == 1\n\ndef unasserted(n):\n    return n + 1\n")
    (r/"describe_subject.py").write_text(
       "import time\nfrom subject import blocks, unasserted\n\ndef describe_fixture():\n"
       "    def it_finishes_unless_the_mutation_blocks_it():\n"
       "        unasserted(2)\n        if not blocks(1):\n            time.sleep(12)\n")
    (r/"pytest.ini").write_text("[pytest]\npython_files = describe_*.py\n")
    status.write_text(json.dumps({"watch":"running","run_id":run,"revision":"b"*40})+"\n")
    with (e/"lock").open("wb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        env=os.environ | {"PYTEST_DISABLE_PLUGIN_AUTOLOAD":"1","PYTHONDONTWRITEBYTECODE":"1",
                          "PYTEST_PLUGINS":"pytest_describe.plugin"}
        p=subprocess.Popen([sys.executable,str(HERE/"channel.py"),"--checkout",d,
                          "--status",str(status),"--events-dir",str(e)],env=env,cwd=ROOT,
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0)
        sel=selectors.DefaultSelector(); sel.register(p.stdout, selectors.EVENT_READ)
        def send(**v): p.stdin.write((json.dumps({"jsonrpc":"2.0"} | v)+"\n").encode())
        def read(timeout):
            if not sel.select(timeout): return None
            line=p.stdout.readline()
            assert line, p.stderr.read().decode()
            return json.loads(line)
        try:
            send(method="initialize", id=1, params={"protocolVersion":"2025-11-25"})
            assert read(3)["result"]["capabilities"]["experimental"]["claude/channel"] == {}
            send(method="notifications/initialized")
            assert read(1.5) is None
            runner=subprocess.Popen([sys.executable,"-m","pytest","-p","leela","-p","no:cacheprovider",
                         "--target","subject.py","--leela-jsonl",str(events),"-q"],cwd=r,env=env,
                         stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            got=[]
            try:
                while runner.poll() is None:
                    n=read(1)
                    if n: got.append(n)
                while True:
                    n=read(2.3)
                    if not n: break
                    got.append(n)
                print(runner.stdout.read().decode())
            finally:
                if runner.poll() is None: runner.terminate()
                runner.wait(timeout=3)
            rows=[json.loads(line) for line in events.read_text().splitlines()]
            expected={(str(row["mutant_id"]),row["verdict"]) for row in rows if row["verdict"] in ("survived","timeout")}
            assert set(signal for _,signal in expected)=={"survived","timeout"},rows
            assert all(n["method"]=="notifications/claude/channel" for n in got),got
            actual=[]
            for n in got:
                m=n["params"]["meta"]
                if m["signal"]=="batch":
                    assert m["omitted_count"]=="0"
                    actual.extend((str(mutant),signal) for signal,mutant in json.loads(m["findings"]))
                else:
                    actual.append((m["mutant_id"],m["signal"]))
            assert len(got)==2 and got[0]["params"]["meta"]["signal"]=="timeout",got
            assert len(actual)==len(set(actual)) and set(actual)==expected,(actual,expected)
            print("REAL_RUNNER_STDIO_MATCH", actual)
        finally:
            p.stdin.close()
            p.wait(timeout=5)
