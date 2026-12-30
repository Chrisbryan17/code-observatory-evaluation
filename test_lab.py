"""Independent fixture shape, trace, diff, replay and negative-control tests."""
import ast
import contextlib
import importlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import lab


class SyntheticLab(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory(prefix='observatory-test-')
        cls.out=Path(cls.tmp.name)
        cls.data=lab.package(cls.out)
        cls.repo=cls.out/'repo'
        cls.case=cls.data['case']

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_actual_large_parseable_repo(self):
        files=sorted(self.repo.rglob('*.py'))
        self.assertEqual(len(files),167)
        physical=nonblank=symbols=0
        for f in files:
            source=f.read_text()
            tree=ast.parse(source,filename=f.relative_to(self.repo).as_posix())
            physical+=len(source.splitlines())
            nonblank+=sum(bool(line.strip()) for line in source.splitlines())
            symbols+=sum(isinstance(n,ast.FunctionDef) for n in ast.walk(tree))
        self.assertEqual(physical,self.data['meta']['sourceLOC'])
        self.assertGreaterEqual(physical,100000)
        self.assertGreaterEqual(nonblank,95000)
        self.assertGreaterEqual(symbols,5600)

    def test_changes_are_real_and_overlapping(self):
        changes=self.data['changes']
        self.assertEqual(len(changes),40)
        self.assertEqual(len({c['actor'] for c in changes}),40)
        previous={}
        count=0
        for c in changes:
            self.assertIs(c['synthetic'],True)
            for f in c['files']:
                count+=1
                path=f['path']
                self.assertTrue((self.repo/path).is_file())
                self.assertNotEqual(f['sha256Before'],f['sha256After'])
                if path in previous:
                    self.assertEqual(previous[path],f['sha256Before'])
                previous[path]=f['sha256After']
                patch=(self.out/f['patch']).read_text()
                self.assertIn('--- a/'+path,patch)
                self.assertIn('+++ b/'+path,patch)
                self.assertIn(f['before'],patch)
                self.assertIn(f['after'],patch)
        self.assertEqual(count,162)
        key_changes=[(c['id'],f['lines']) for c in changes for f in c['files']
                     if f['path']=='commerce/keys.py']
        self.assertEqual(key_changes,[('SIM-17',[8]),('SIM-39',[8])])
        for path, expected in previous.items():
            self.assertEqual(lab.digest((self.repo/path).read_text()),expected)

    def test_actual_redelivery_violation_and_repair(self):
        t=self.case['test']
        self.assertEqual((t['expected'],t['actual'],t['first'],t['retry']),
                         (1250,2500,1250,1250))
        before=self.case['trace']
        after=self.case['traceAfter']
        key=lambda rows:[e['return'] for e in rows if e['sid'].endswith('#idempotency_key')]
        self.assertEqual(key(before),['delivery:delivery-A','delivery:delivery-B'])
        self.assertEqual(key(after),['refund:rf-048','refund:rf-048'])
        self.assertEqual(after[-1]['return']['actual'],1250)
        self.assertEqual(after[-1]['return']['retry'],0)
        self.assertFalse(any(e['sid'].startswith('commerce/audit.py#') for e in before))
        self.assertEqual([e['sid'] for e in before if e.get('role')=='mismatch'],
                         ['commerce/keys.py#idempotency_key','commerce/regression.py#test_redelivery'])

    def test_trace_events_exact_source_lines(self):
        for row in self.case['trace']+self.case['traceAfter']:
            relative,name=row['sid'].split('#')
            source=(self.repo/relative).read_text()
            definitions=[n for n in ast.walk(ast.parse(source)) if isinstance(n,ast.FunctionDef) and n.name==name]
            self.assertEqual(len(definitions),1)
            self.assertLessEqual(definitions[0].lineno,row['line'])
            self.assertLessEqual(row['line'],definitions[0].end_lineno)
            # Trace return may be continuation line, but lies within exact function.
            self.assertTrue(row['locals'] or 'return' in row)

    def test_negative_controls_separate_distinct_refunds(self):
        self.assertEqual(len(self.case['controls']),5)
        self.assertEqual([(c['before'],c['after']) for c in self.case['controls']],
                         [('FAIL','PASS')]+[('PASS','PASS')]*4)
        distinct=next(c for c in self.case['controls'] if c['id']=='test_distinct_refunds')
        self.assertEqual((distinct['actualBefore'],distinct['actualAfter']),(2000,2000))

    def test_manual_edit_and_retest_cli(self):
        with tempfile.TemporaryDirectory(prefix='observatory-edited-') as temp:
            from shutil import copytree
            root=Path(temp)
            copytree(self.repo/'commerce',root/'commerce')
            cmd=[sys.executable,'-I','-B',str(lab.HERE/'lab.py'),'--retest','--repo',str(root)]
            before=subprocess.run(cmd,text=True,capture_output=True,timeout=30)
            self.assertEqual(before.returncode,1,before.stderr)
            self.assertIn('FAIL test_redelivery',before.stdout)
            path=root/'commerce/keys.py'
            path.write_text(path.read_text().replace(lab.BUG,lab.FIX))
            after=subprocess.run(cmd,text=True,capture_output=True,timeout=30)
            self.assertEqual(after.returncode,0,after.stderr)
            self.assertEqual(after.stdout.count('PASS '),5)

    def test_reproducible_source_and_patch_records(self):
        with tempfile.TemporaryDirectory(prefix='observatory-reproduce-') as temp:
            replay=lab.package(Path(temp))
            self.assertEqual(replay['meta']['sourceSha256'],self.data['meta']['sourceSha256'])
            self.assertEqual(replay['changes'],self.data['changes'])
            self.assertEqual(replay['case'],self.data['case'])

    def test_generated_policy_executes(self):
        # A synthetic domain crosses three import-linked normalizers and
        # performs an actual arithmetic policy decision.
        script=('import sys; sys.path.insert(0,sys.argv[1]); '
                'from operations.inventory.settlement import settlement_web; '
                'print(settlement_web({"amount_cents":2000,"quantity":30,"rate":"1.10"}))')
        r=subprocess.run([sys.executable,'-I','-B','-c',script,str(self.repo)],text=True,
                         capture_output=True,timeout=30)
        self.assertEqual(r.returncode,0,r.stderr)
        result=ast.literal_eval(r.stdout)
        self.assertIs(result['accepted'],True)
        self.assertEqual((result['stage'],result['route'],result['quantity']),('settlement','web',30))


if __name__=='__main__':
    unittest.main(verbosity=2)
