#!/usr/bin/env python3
"""Fails if an inventory's group_vars/all sets a name the shared design sets (ADR 0013).

Ansible's precedence: the playbook's group_vars/all (the design) beats an inventory's
group_vars/all, so such a value would be silently ignored. Set it in a group file
(xray_entry.yml, ...) or host_vars instead. Encrypted files (the vault) are skipped.
Used by the lint workflow."""
import glob
import sys

import yaml


def keys(paths):
    out = {}
    for p in paths:
        with open(p, encoding="utf-8") as f:
            text = f.read()
        if text.startswith("$ANSIBLE_VAULT"):
            continue
        for k in (yaml.safe_load(text) or {}):
            out.setdefault(k, p)
    return out


design = keys(glob.glob("ansible/group_vars/all/*.yml"))
status = 0
for inv in sorted(glob.glob("ansible/inventories/*/")):
    mine = keys(glob.glob(inv + "group_vars/all/*.yml") + glob.glob(inv + "group_vars/all.yml"))
    for k in sorted(set(mine) & set(design)):
        print(f"IGNORED BY ANSIBLE: {mine[k]} sets '{k}', which {design[k]} (the design) also sets.")
        status = 1
if status == 0:
    print("No inventory's group_vars/all overrides a design name.")
sys.exit(status)
