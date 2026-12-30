# Code Observatory — standalone synthetic debugging evaluation

A local, offline Python source-reading and code-forensics workbench. Open `Code-Observatory.html` in a modern browser supporting gzip DecompressionStream. The embedded snapshot is a newly regenerated fictional commerce fixture, not live business data or private Aether infrastructure.

## Walkthrough

1. Follow **Failure trace**: one logical refund, two delivery IDs, 2,500 cents credited rather than 1,250.
2. Open `commerce/keys.py:8` and inspect the `delivery_id` variable. The message delivery identity is not the business transaction identity.
3. Compare patch and show repaired run: deduplicate by immutable refund ID. Same inputs, independently executed, 1,250 cents credited. Four separate controls pass before and after.
4. Zoom out to the repository map and inspect static calls, actual recorded returns and overlapping fictional edits. Static adjacency is not proof of execution or causation.

## Reproduction

Python 3.10+ standard library; Node.js is optional for visualization assertions.

```sh
python -B -m unittest -v test_indexer test_lab
python -B lab.py
node test_viz.js
python -B build.py lab-output/repo -o Rebuilt-Observatory.html --evidence lab-output/evidence.json
```

The first fixture intentionally contains the duplicate refund defect. `python -B lab.py --retest` fails until the single line is changed from the delivery ID to the refund ID; then it passes. No real payment, network or customer record is involved. Generated `lab-output/` is local and not committed.

## Verified scope

Fresh release tests: 26/26 Python checks, 25/25 diagram assertions, 167 synthetic Python files and 112,223 physical lines, 5,933 symbols, 5,905 statically resolved local calls; source binding 167/167. The original historical desktop/mobile UI evaluation also passed 26/26 checks. The freshly regenerated HTML has a different timing stamp and is not claimed to be the byte-identical historical artifact. No production claim, live runtime integration, full interprocedural analysis, or authorship accusation.

Existing original source files are copied byte-for-byte from the verified standalone project; generated demo is freshly rebuilt. Only those files and the synthetic snapshot are distributed. Private project/bridge integration, host configuration, raw local filesystem paths, proprietary Aether code, credentials and actual customer data are excluded. The original visual methodology credited Unslop by Damir Sokolovsky (CC BY 4.0); see https://github.com/heydamir/unslop. No third-party visual assets are included; external tools retain their own licenses. See LICENSE and MANIFEST.json.
