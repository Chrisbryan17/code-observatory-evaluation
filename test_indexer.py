from __future__ import annotations
import base64
import gzip
import hashlib
import subprocess
import json
import tempfile
import unittest
from pathlib import Path
from indexer import index, source_sha
from build import inject, read_evidence, git_history

class IndexTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="code-observatory-test-")
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def write(self, path, text):
        p = self.root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def symbols(self):
        payload = index(self.root, "T")
        return payload, {s["id"]: s for m in payload["modules"] for s in m["symbols"]}

    def test_alias_cross_file_source_span_and_variables(self):
        self.write("ledger.py", "def settle(net):\n    total = net + 1\n    return total\n")
        self.write("service.py", "from ledger import settle as credit\n\ndef run(net):\n    total = credit(net)\n    return total\n")
        data, symbols = self.symbols()
        self.assertEqual(data["meta"]["sourceFiles"], 2)
        self.assertEqual(data["meta"]["sourceLines"], 8)
        s = symbols["service.py#run"]
        self.assertEqual((s["a"],s["b"]), (3,5))
        self.assertEqual(s["calls"], [{"n":"credit","l":4,"t":"ledger.py#settle"}])
        self.assertEqual(s["v"]["net"], [{"l":3,"k":"arg"},{"l":4,"k":"read"}])
        self.assertEqual(s["v"]["total"], [{"l":4,"k":"write"},{"l":5,"k":"read"}])
        module = next(m for m in data["modules"] if m["path"]=="service.py")
        self.assertEqual(module["imports"][0]["t"], "ledger.py")
        self.assertEqual(module["sha256"], source_sha(module["text"]))

    def test_module_alias_and_dotted_package(self):
        self.write("pkg/__init__.py", "")
        self.write("pkg/inner.py", "def settle(x):\n    return x\n")
        self.write("run.py", "import pkg.inner\nimport pkg.inner as service\ndef run(x):\n    service.settle(x)\n    pkg.inner.settle(x)\n    pkg.unknown.settle(x)\n")
        _, syms = self.symbols()
        self.assertEqual([e["t"] for e in syms["run.py#run"]["calls"]], ["pkg/inner.py#settle", "pkg/inner.py#settle", None])

    def test_relative_imports(self):
        self.write("pkg/__init__.py", "")
        self.write("pkg/ledger.py", "def settle(x):\n    return x\n")
        self.write("pkg/api.py", "from .ledger import settle as settle_now\nfrom . import ledger as book\ndef run(x):\n    return settle_now(x) + book.settle(x)\n")
        _, syms = self.symbols()
        self.assertEqual([e["t"] for e in syms["pkg/api.py#run"]["calls"]], ["pkg/ledger.py#settle"] * 2)

    def test_src_layout_alias(self):
        self.write("src/p/__init__.py", "")
        self.write("src/p/m.py", "def f(x):\n    return x\n")
        self.write("src/p/runner.py", "from p.m import f\ndef run(x):\n    return f(x)\n")
        _, syms = self.symbols()
        self.assertEqual(syms["src/p/runner.py#run"]["calls"][0]["t"], "src/p/m.py#f")

    def test_shadow_dynamic_and_wildcard(self):
        self.write("ledger.py", "def settle(x):\n    return x\n")
        self.write("r.py", "from ledger import settle\n\ndef one(settle, obj):\n    settle(1)\n    obj.settle(2)\n    getattr(obj, 'settle')(3)\n\ndef two():\n    settle = lambda x:x\n    settle(0)\n\ndef three():\n    from ledger import *\n")
        # Python parser allows import * under function AST though compiler would reject; verify shadow controls in valid file.
        self.write("r.py", "from ledger import settle\n\ndef one(settle, obj):\n    settle(1)\n    obj.settle(2)\n    getattr(obj, 'settle')(3)\n\ndef two():\n    settle = lambda x:x\n    settle(0)\n")
        self.write("wild.py", "from ledger import *\ndef run():\n    settle(0)\n")
        _, syms = self.symbols()
        for key in ("r.py#one","r.py#two","wild.py#run"):
            self.assertTrue(all(c["t"] is None for c in syms[key]["calls"]))

    def test_nested_class_and_decorated_spans(self):
        self.write("a.py", "def outer(x):\n    def child(y):\n        return y\n    return child(x)\n\nclass C:\n    @staticmethod\n    def method(z):\n        return z\n")
        _, syms = self.symbols()
        self.assertEqual(set(syms), {"a.py#outer", "a.py#outer.child", "a.py#C", "a.py#C.method"})
        self.assertEqual(syms["a.py#outer"]["calls"][0]["t"], "a.py#outer.child")
        self.assertNotIn("y", syms["a.py#outer"]["v"])
        self.assertEqual((syms["a.py#C.method"]["a"],syms["a.py#C.method"]["b"]), (7,9))

    def test_duplicates_and_mutated_module_alias(self):
        self.write("a.py", "def f(): return 1\ndef f(): return 2\ndef run(): return f()\n")
        self.write("b.py", "import a\n\ndef run():\n    a.f = lambda: 3\n    return a.f()\n")
        _, syms = self.symbols()
        self.assertIn("a.py#f~2", syms)
        self.assertIsNone(syms["a.py#run"]["calls"][0]["t"])
        self.assertIsNone(syms["b.py#run"]["calls"][0]["t"])

    def test_conditionals_are_uncertain(self):
        self.write("a.py", "if x:\n    def f(): return 2\n\ndef run(): return f()\n")
        _, syms = self.symbols()
        self.assertIsNone(syms["a.py#run"]["calls"][0]["t"])

    def test_augmented_assign_events(self):
        self.write("a.py", "def f(x):\n    x += 1\n    return x\n")
        _, syms = self.symbols()
        self.assertEqual(syms["a.py#f"]["v"]["x"], [{"l":1,"k":"arg"},{"l":2,"k":"read"},{"l":2,"k":"write"},{"l":3,"k":"read"}])

    def test_skip_dependency_include_syntax_fault_and_never_execute(self):
        self.write("vendor/a.py", "def should_not_scan(): pass")
        self.write(".venv/a.py", "def should_not_scan(): pass")
        self.write("broken.py", "def test(:\n")
        self.write("main.py", "raise RuntimeError('must not execute')\ndef f(): pass\n")
        payload, syms = self.symbols()
        self.assertEqual({m["path"] for m in payload["modules"]}, {"broken.py","main.py"})
        self.assertEqual(payload["issues"][0]["kind"], "syntax")
        self.assertEqual(set(syms), {"main.py#f"})

    def test_stable_ids_and_not_confuse_module_collisions(self):
        self.write("pkg.py", "def f(): pass")
        self.write("pkg/__init__.py", "def f(): pass")
        self.write("r.py", "import pkg\ndef run(): pkg.f()\n")
        first, syms = self.symbols()
        self.assertIsNone(syms["r.py#run"]["calls"][0]["t"])
        self.assertEqual(sorted(syms),sorted(self.symbols()[1]))

    def test_builder_injection_round_trip_is_opaque(self):
        self.write("template.html", "<style>__CSS__</style><script>let data='__DATA64__';__JS__</script>")
        self.write("ui.css", "a {color: red}")
        self.write("ui.js", "const sample='__DATA64__'")
        payload = {"text":"<script>break()</script>", "schema":"fake-test"}
        html, _, _ = inject(payload,self.root)
        value = html.partition("let data='")[2].partition("'")[0]
        self.assertEqual(json.loads(gzip.decompress(base64.b64decode(value))), payload)
        self.assertNotIn("<script>break()", html)
        self.assertIn("const sample='__DATA64__'",html)

    def test_evidence_cannot_override_index(self):
        p=self.write("extra.json", '{"case":{"name":"evidence"},"modules":[1],"schema":"counterfeit","resources":{}}')
        self.assertEqual(read_evidence(p), {"case":{"name":"evidence"},"resources":{}})
        p.write_text('{"changes":false}')
        with self.assertRaises(ValueError):
            read_evidence(p)

    def test_manifest_all_partial_unattested(self):
        self.write("ledger.py", "def credit(x): return x")
        self.write("api.py", "from ledger import credit")
        def data(): return index(self.root)
        hashes = {m["path"]: m["sha256"] for m in data()["modules"]}
        meta = {"sourceHashes":hashes, "sourceSha256":hashlib.sha256(json.dumps(hashes,sort_keys=True).encode()).hexdigest(), "synthetic":True}
        p=self.write("evidence.json", json.dumps({"meta":meta, "case":{"title":"synthetic"}}))
        full=data(); self.assertEqual(read_evidence(p,full), {"case":{"title":"synthetic"}})
        self.assertEqual(full["meta"]["evidenceBinding"]["status"],"matched")
        self.assertTrue(full["meta"]["synthetic"])
        meta.pop("sourceSha256"); meta["sourceHashes"]={"ledger.py":hashes["ledger.py"]}
        p.write_text(json.dumps({"meta":meta,"case":{}}))
        partial=data(); read_evidence(p,partial)
        self.assertEqual(partial["meta"]["evidenceBinding"]["status"],"partial")
        p.write_text(json.dumps({"meta":{"synthetic":True},"case":{}}))
        unattested=data(); read_evidence(p,unattested)
        self.assertEqual(unattested["meta"]["evidenceBinding"]["status"],"unattested")
        self.assertNotIn("synthetic",unattested["meta"])

    def test_manifest_stale_unrelated_bad_aggregate_rejected(self):
        self.write("ledger.py", "def credit(x): return x")
        data=index(self.root)
        for manifest,expected in [
            ({"ledger.py":"0"*64},"hash mismatch"),
            ({"unrelated.py":"0"*64},"source missing")]:
            p=self.write("evidence.json", json.dumps({"meta":{"sourceHashes":manifest}}))
            with self.assertRaisesRegex(ValueError,expected):
                read_evidence(p,data)
        p.write_text(json.dumps({"meta":{"sourceHashes":{"ledger.py":data["modules"][0]["sha256"]},"sourceSha256":"0"*64}}))
        with self.assertRaisesRegex(ValueError,"aggregate SHA256 mismatch"):
            read_evidence(p,data)

    def test_visualization_bundle_precedes_ui(self):
        self.write("template.html", "__CSS__|__JS__|__DATA64__")
        self.write("ui.css", "")
        self.write("viz.js", "let viz = 1")
        self.write("ui.js", "(function(){return viz})()")
        html,_,_=inject({},self.root)
        self.assertIn("let viz = 1\n;\n(function(){return viz})()",html)

    def test_git_history_exact_local_paths_no_personal_metadata(self):
        def git(*args):
            subprocess.run(["git","-C",str(self.root),*args],check=True,capture_output=True,timeout=15)
        git("init","-q")
        self.write("src/ledger.py", "def credit(x): return x")
        self.write("elsewhere.py", "def elsewhere(): pass")
        git("add","src/ledger.py","elsewhere.py")
        git("-c","user.name=Test Author","-c","user.email=notreal@example.invalid","commit","-qm","Test commit")
        source=index(self.root/"src")
        history,warn=git_history(self.root/"src",source["modules"])
        self.assertIsNone(warn)
        self.assertEqual(len(history),1)
        self.assertEqual(history[0]["files"],["ledger.py"])
        encoded=json.dumps(history)
        self.assertNotIn("notreal@example.invalid",encoded)
        self.assertNotIn("Test Author",encoded)
        self.assertNotIn("Test commit",encoded)

    def test_optional_git_nonrepo_warning(self):
        history, warning = git_history(self.root, [])
        self.assertEqual(history,[])
        self.assertIsNotNone(warning)

if __name__ == "__main__":
    unittest.main()

