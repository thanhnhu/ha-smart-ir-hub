# CLAUDE.md

Smart IR Hub: a Home Assistant custom integration (`custom_components/smart_ir_hub`) for infrared
appliances with two-way remote sync. Pure Python, nothing to compile.

## Where to run things

The Windows machine is for editing and git only. **Run tests on the Oracle VPS**
(`ssh oracle`, Ubuntu aarch64, 4 cores), not on Windows and not in WSL.
If `ssh oracle` is unreachable, say so instead of running them somewhere else.

Sync and test (venv already at `~/ha-smart-ir-hub/.venv`, takes about 40 s):

```bash
tar --exclude=.git --exclude=.venv -cf - . | ssh oracle 'mkdir -p ~/ha-smart-ir-hub && cd ~/ha-smart-ir-hub && tar -xf - && .venv/bin/pytest -n 4 -q -p no:cacheprovider'
```

First time on a new machine:

```bash
ssh oracle 'cd ~/ha-smart-ir-hub && python3 -m venv .venv && .venv/bin/pip install -r requirements_test.txt'
```

`tar` only adds and overwrites. After deleting or renaming a file, remove the old copy on
the VPS too.

## Rules

- The project is in development: keep the version at `1.0.0` and do not bump it.
- `master` is the default branch. Each released version also has a branch named after it
  (`1.0.0`) and a tag `v1.0.0`; for a new version, update `manifest.json`, add the branch and push
  the tag. The tag publishes the GitHub release that HACS offers.
- UI text: edit `strings.json`, `translations/en.json` and `translations/vi.json` together
  (a test compares their keys). English is the default.
- The Home Assistant at home runs a newer release than the test package may provide;
  check the version before relying on a test result.
- Do not copy code from HanJoo IR: its licence does not allow it.
- Do not install into the running Home Assistant or restart it without asking.

After adding or changing codesets, rebuild the search index on the VPS and copy it back:

```bash
ssh oracle 'cd ~/ha-smart-ir-hub && PYTHONPATH=. .venv/bin/python tools/build_index.py && cat custom_components/smart_ir_hub/codes/index.json' > custom_components/smart_ir_hub/codes/index.json
```
