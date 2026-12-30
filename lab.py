#!/usr/bin/env python3
"""Deterministic, offline, fictional code-forensics laboratory. Python stdlib."""
import argparse
import ast
import contextlib
import difflib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone

HERE = Path(__file__).resolve().parent
OUT = HERE / 'lab-output'
DOMAINS = ('accounting receivables invoicing payables tax billing scheduling dispatch stock '
           'procurement suppliers pricing promotions reservations retail fulfillment '
           'shipping returns catalog loyalty support subscriptions contracts operations '
           'capacity facilities records compliance reporting claims reconciliation '
           'forecasting planning inventory warranty collections approvals risk treasury '
           'receipts').split()
DIMENSIONS = ('web store partner mobile kiosk direct assisted wholesale retail recurring '
              'local regional national express standard pickup delivery return exchange '
              'approved review manual priority normal scheduled immediate deferred '
              'domestic export taxable exempt member guest corporate trial renewal').split()
CORE = {
    'commerce/__init__.py': '''"""Fictional refund processing demonstration."""\n''',
    'commerce/keys.py': '''"""Stable refund identity must outlive webhook delivery retries."""


def idempotency_key(event):
    """Create the namespace-qualified key used by the ledger."""
    refund_id = event["refund_id"]
    delivery_id = event["delivery_id"]
    return f"refund:{refund_id}"
''',
    'commerce/ledger.py': '''"""A simple in-memory payment ledger; never contacts a payment service."""


def credit_once(book, key, amount_cents):
    if key in book:
        return 0
    if amount_cents <= 0:
        raise ValueError("refund must be positive")
    book[key] = amount_cents
    return amount_cents


def total_credited(book):
    return sum(book.values())
''',
    'commerce/refunds.py': '''"""Authorize a refund and credit it once under its stable identifier."""
from .keys import idempotency_key
from .ledger import credit_once


def refund_delivery(book, event):
    if event["kind"] != "refund.approved":
        return 0
    amount_cents = event["amount_cents"]
    key = idempotency_key(event)
    credited_cents = credit_once(book, key, amount_cents)
    return credited_cents
''',
    'commerce/webhooks.py': '''"""Ingress adapter: delivery identity is transport metadata, not payment identity."""
from .refunds import refund_delivery
from .audit import record_unhandled


def handle_delivery(book, event):
    if event["kind"] == "refund.approved":
        return refund_delivery(book, event)
    return record_unhandled(event)
''',
    'commerce/audit.py': '''"""An independent non-refund branch, unvisited by the redelivery test."""


def record_unhandled(event):
    return 0


def summarize_delivery_ids(events):
    return sorted({event["delivery_id"] for event in events})
''',
    'commerce/regression.py': '''"""Independent behavioral checks for the fictional payment invariant."""
from .webhooks import handle_delivery
from .ledger import total_credited


def event(refund_id, delivery_id, amount_cents=1250, kind="refund.approved"):
    return {
        "refund_id": refund_id,
        "delivery_id": delivery_id,
        "amount_cents": amount_cents,
        "kind": kind,
    }


def test_redelivery():
    book = {}
    first = event("rf-048", "delivery-A")
    repeated = event("rf-048", "delivery-B")
    accepted_first = handle_delivery(book, first)
    accepted_retry = handle_delivery(book, repeated)
    expected = 1250
    actual = total_credited(book)
    return {"expected": expected, "actual": actual, "first": accepted_first,
            "retry": accepted_retry, "keys": sorted(book)}


def test_single():
    book = {}
    handle_delivery(book, event("rf-048", "delivery-A"))
    return {"expected": 1250, "actual": total_credited(book)}


def test_distinct_refunds():
    book = {}
    handle_delivery(book, event("rf-048", "delivery-A", 1250))
    handle_delivery(book, event("rf-049", "delivery-B", 750))
    return {"expected": 2000, "actual": total_credited(book)}


def test_exact_duplicate():
    book = {}
    handle_delivery(book, event("rf-048", "delivery-A"))
    handle_delivery(book, event("rf-048", "delivery-A"))
    return {"expected": 1250, "actual": total_credited(book)}


def test_nonrefund():
    book = {}
    handle_delivery(book, event("rf-050", "delivery-C", 800, "payment.created"))
    return {"expected": 0, "actual": total_credited(book)}
'''
}
BUG = '    return "delivery:" + delivery_id'
FIX = '    return "refund:" + refund_id'


def digest(s):
    return hashlib.sha256(s.encode('utf-8')).hexdigest()


def put(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8', newline='\n')


def domain_module(domain, stage, stage_index):
    previous = ('intake', 'policy', 'pricing', 'settlement')[stage_index - 1] if stage_index else None
    code = [f'"""Fictional {domain} {stage} rules. Generated for static-analysis load testing."""',
            'from decimal import Decimal']
    if previous:
        code.append(f'from .{previous} import normalize_record as upstream_normalize')
    code += ['', 'REVIEW_LIMIT = 100', '', '', 'def normalize_record(record):',
             '    """Normalize only the fields needed by this stage."""',
             '    source = upstream_normalize(record) if record.get("normalized") is not True else record' if previous else '    source = record',
             '    amount = int(source.get("amount_cents", 0))',
             '    quantity = max(0, int(source.get("quantity", 1)))',
             '    rate = Decimal(str(source.get("rate", "1.0")))',
             '    return {**source, "amount_cents": amount, "quantity": quantity,',
             '            "rate": str(rate), "normalized": True}', '', '']
    # Distinct deterministic policy variants: each is executable, parameterized,
    # uses upstream stage normalization, and has a local result contract.
    for i, dimension in enumerate(DIMENSIONS):
        floor = 5 + (i * 13 + stage_index * 17) % 85
        limit = 1 + (i + stage_index * 9) % 25
        code += [
            f'def {stage}_{dimension}(record):',
            f'    """Evaluate {domain} {stage} policy for the {dimension} route."""',
            '    normalized = normalize_record(record)',
            '    quantity = normalized["quantity"]',
            '    amount = normalized["amount_cents"]',
            '    rate = Decimal(normalized["rate"])',
            f'    if quantity < {limit}:',
            '        return {"accepted": False, "reason": "minimum_quantity", "net": 0}',
            f'    adjustment = int(amount * rate / Decimal({100 + floor}))',
            '    net = amount * quantity - adjustment',
            '    requires_review = net > REVIEW_LIMIT * 100',
            '    if net < 0:',
            '        return {"accepted": False, "reason": "negative_total", "net": net}',
            '    return {"accepted": True,',
            '            "net": net, "requires_review": requires_review,',
            f'            "stage": "{stage}", "route": "{dimension}",',
            '            "quantity": quantity, "adjustment": adjustment}',
            '', '']
    return '\n'.join(code) + '\n'


def change_file(repo, output, ident, rel, old, new):
    path = repo / rel
    before = path.read_text(encoding='utf-8')
    if before.count(old) != 1:
        raise ValueError(f"expected one changed span in {rel}")
    after = before.replace(old, new, 1)
    line = before[:before.index(old)].count('\n') + 1
    patch = ''.join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                        fromfile=f'a/{rel}', tofile=f'b/{rel}'))
    name = f'changes/{ident}-{rel.replace("/", "_")}.patch'
    put(output / name, patch)
    put(path, after)
    return {'path':rel, 'lines':[line], 'patch':name, 'before':old.strip(),
            'after':new.strip(), 'sha256Before':digest(before), 'sha256After':digest(after)}


def generate_tree(output):
    repo = output / 'repo'
    for rel, source in CORE.items():
        put(repo / rel, source)
    stages = ('intake','policy','pricing','settlement')
    for domain in DOMAINS:
        for index, stage in enumerate(stages):
            put(repo / 'operations' / domain / (stage+'.py'), domain_module(domain, stage, index))
    changes = []
    for i, domain in enumerate(DOMAINS, 1):
        ident = f'SIM-{i:02d}'
        files = [change_file(repo, output, ident, f'operations/{domain}/{stage}.py',
                             'REVIEW_LIMIT = 100', f'REVIEW_LIMIT = {100 + i * 3 + index}')
                 for index, stage in enumerate(stages)]
        title=f'Calibrate fictional {domain} review thresholds'
        if i == 17:
            files.append(change_file(repo, output, ident, 'commerce/keys.py',
                                     '    return f"refund:{refund_id}"', FIX))
            title += '; normalize refund key format'
        if i == 39:
            files.append(change_file(repo, output, ident, 'commerce/keys.py', FIX, BUG))
            title += '; accidentally couple key to transport identity'
        stamp = (datetime(2026,1,1,tzinfo=timezone.utc) + timedelta(minutes=i*7)).isoformat()
        changes.append({'id':ident,'actor':f'Simulated worker {i:02d}','title':title,
                        'timestamp':stamp,'synthetic':True,'files':files})
    return changes


TRACE_NAMES = {'test_redelivery','handle_delivery','refund_delivery','idempotency_key','credit_once','total_credited'}


def capture(repo):
    """Executed explicitly in a new interpreter against the generated local fixture."""
    sys.path.insert(0, str(repo))
    from commerce import regression
    records=[]
    def tracer(frame, kind, result):
        # Filter by real fixture path, filename and symbol; avoid scanning outside.
        if kind != 'return' or frame.f_code.co_name not in TRACE_NAMES:
            return tracer
        p = Path(frame.f_code.co_filename).resolve()
        try:
            rel = p.relative_to(repo).as_posix()
        except ValueError:
            return tracer
        if not rel.startswith('commerce/'):
            return tracer
        name = frame.f_code.co_name
        variables = frame.f_locals
        ev = variables.get('event',{})
        vals = {k:variables[k] for k in ('refund_id','delivery_id','key','amount_cents',
                                          'credited_cents','accepted_first','accepted_retry',
                                          'expected','actual') if k in variables}
        if isinstance(ev,dict):
            vals.update({k:ev[k] for k in ('refund_id','delivery_id','amount_cents','kind') if k in ev})
        if 'book' in variables:
            vals['book'] = dict(variables['book'])
        detail = ', '.join(f'{k}={v!r}' for k,v in vals.items())
        label = name.replace('_',' ')
        row = {'sid':f'{rel}#{name}', 'line':frame.f_lineno,
               'label':label, 'value':json.dumps(result,sort_keys=True) if isinstance(result,dict) else str(result),
               'detail':detail,'locals':vals,'return':result,'role':'observation'}
        if name=='test_redelivery' and result['expected'] != result['actual']:
            row['role']='mismatch'
        records.append(row)
        return tracer
    sys.settrace(tracer)
    try:
        primary = regression.test_redelivery()
    finally:
        sys.settrace(None)
    results={'test_redelivery':primary}
    for name in ('test_single','test_distinct_refunds','test_exact_duplicate','test_nonrefund'):
        results[name]=getattr(regression,name)()
    return {'results':results,'trace':records}


def run_capture(repo):
    # -B prevents artifacts inside the inspected tree, -I isolates user imports,
    # script then deliberately inserts this synthetic fixture root.
    result = subprocess.run([sys.executable,'-I','-B',str(Path(__file__).resolve()),
                             '--_capture','--repo',str(repo.resolve())],
                            check=True, capture_output=True, text=True, timeout=30)
    return json.loads(result.stdout)


def package(output):
    start=time.perf_counter()
    changes=generate_tree(output)
    repo=output/'repo'
    before=run_capture(repo)
    target=repo/'commerce/keys.py'
    buggy=target.read_text(encoding='utf-8')
    assert buggy.count(BUG)==1
    fixed=buggy.replace(BUG,FIX,1)
    line=buggy[:buggy.index(BUG)].count('\n')+1
    # Copy only the real seven-file case into a temporary isolated test tree.
    with tempfile.TemporaryDirectory(prefix='observatory-repair-') as temp:
        treeroot=Path(temp)
        shutil.copytree(repo/'commerce',treeroot/'commerce')
        put(treeroot/'commerce/keys.py',fixed)
        after=run_capture(treeroot)
    labels={'test_redelivery':'Same refund, new delivery ID','test_single':'Single refund',
            'test_distinct_refunds':'Two distinct refunds','test_exact_duplicate':'Identical delivery replay',
            'test_nonrefund':'Non-refund event'}
    controls=[]
    for name, description in labels.items():
        b,a=before['results'][name],after['results'][name]
        controls.append({'id':name,'name':description,
                         'before':'PASS' if b['actual']==b['expected'] else 'FAIL',
                         'after':'PASS' if a['actual']==a['expected'] else 'FAIL',
                         'expected':b['expected'],'actualBefore':b['actual'],'actualAfter':a['actual'],
                         'source':f'commerce/regression.py#{name}','unit':'cents'})
    case_result=before['results']['test_redelivery']
    patch=''.join(difflib.unified_diff(buggy.splitlines(True),fixed.splitlines(True),
                        fromfile='a/commerce/keys.py',tofile='b/commerce/keys.py'))
    put(output/'repair.patch',patch)
    files=sorted(repo.rglob('*.py'))
    loc=sum(len(f.read_text().splitlines()) for f in files)
    hashes={f.relative_to(repo).as_posix():digest(f.read_text()) for f in files}
    trace=before['trace']
    # Highlight actual first changed return value on the observed selected path.
    opposing=after['trace']
    previous_buggy = previous_fixed = None
    for i,row in enumerate(trace):
        if row['sid'].endswith('#idempotency_key') and i<len(opposing):
            if row['return']!=opposing[i]['return']:
                row['detail']+='; repaired call returns '+str(opposing[i]['return'])
            if previous_buggy is not None and row['return']!=previous_buggy and opposing[i]['return']==previous_fixed:
                row['role']='mismatch'
                row['detail']+='; same immutable refund, different buggy key on redelivery'
            previous_buggy,previous_fixed=row['return'],opposing[i]['return']
    evidence={'changes':changes,'resources':{
        'runner':'commerce/webhooks.py#handle_delivery',
        'review':'commerce/regression.py#test_redelivery',
        'database':'commerce/ledger.py#credit_once'},
        'case':{
            'title':'Redelivery double-credit',
            'summary':'The transport assigned a new delivery ID to the same refund. The ledger sees a different deduplication key and credits it twice.',
            'test':{'id':'test_redelivery','expected':case_result['expected'],'actual':case_result['actual'],
                    'unit':'cents','first':case_result['first'],'retry':case_result['retry']},
            'culprit':'commerce/keys.py#idempotency_key','culpritLine':line,
            'invariant':'A refund ID must be credited at most once, regardless of how many delivery IDs arrive.',
            'trace':trace,'traceAfter':after['trace'],'controls':controls,
            'diff':{'path':'commerce/keys.py','line':line,'before':BUG.strip(),'after':FIX.strip(),
                    'patch':'repair.patch','unified':patch,'sha256Before':digest(buggy),'sha256After':digest(fixed)},
            'method':'Actual Python return events and named locals from explicit before/after isolated fixture executions. Selected observed call path, not proof of minimal causal slice. Key overlap in simulated changes is provenance, not blame.',
            'simulated':True},
        'meta':{'synthetic':True,'sourceFiles':len(files),'sourceLOC':loc,
                'sourceSha256':digest(json.dumps(hashes,sort_keys=True)),
                'sourceHashes':hashes,'generationSeconds':round(time.perf_counter()-start,4),
                'changeBundles':len(changes)}}
    put(output/'evidence.json',json.dumps(evidence,indent=2,ensure_ascii=False)+'\n')
    return evidence


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,default=OUT,help='new or existing generated fixture directory')
    p.add_argument('--repo',type=Path,default=OUT/'repo')
    p.add_argument('--retest',action='store_true',help='execute current edited synthetic demo; exit 1 on failed invariant')
    p.add_argument('--_capture',action='store_true',help=argparse.SUPPRESS)
    a=p.parse_args()
    if a._capture:
        print(json.dumps(capture(a.repo.resolve())))
        return 0
    if a.retest:
        result=run_capture(a.repo)
        for name,r in result['results'].items():
            print(f"{'PASS' if r['expected']==r['actual'] else 'FAIL'} {name}: expected={r['expected']}, actual={r['actual']} cents")
        return int(any(r['expected']!=r['actual'] for r in result['results'].values()))
    evidence=package(a.output.resolve())
    print(json.dumps({'fixture':str(a.output),'files':evidence['meta']['sourceFiles'],
                      'LOC':evidence['meta']['sourceLOC'],'bundles':len(evidence['changes']),
                      'generationSeconds':evidence['meta']['generationSeconds'],
                      'controls':evidence['case']['controls']},indent=2))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
