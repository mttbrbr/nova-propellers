"""Bring the optimum of a block workflow back into the section it was opened from.

The design optimiser returns the best candidate as its specification (``spec``) and the settings it gave to the blocks
after it (``block_settings``: {block id: {setting path: value}}). A section workflow names its blocks after the groups of
the section record (``battery`` → ``config['battery']``), so a setting lands in the record; the rotor geometry of the
optimum is either part of the record (a parametric drone propeller) or a change to the version's rotor, returned as
``spec_changes`` (dotted path → value) for the Design flow, where a run version becomes a new version."""
import copy
import math

SPEC_GROUPS = ('geometry', 'operating')


def set_path(target, path, value):
    """Set ``a.b.0.c`` in nested dicts and lists (created when missing)."""
    parts = path.split('.')
    node = target
    for i, part in enumerate(parts[:-1]):
        key = int(part) if isinstance(node, list) else part
        if isinstance(node, dict) and not isinstance(node.get(key), (dict, list)):
            node[key] = [] if parts[i + 1].isdigit() else {}
        node = node[key]
    last = parts[-1]
    if isinstance(node, list):
        node[int(last)] = value
    else:
        node[last] = value


def spec_changes(current, optimum, groups=SPEC_GROUPS):
    """Scalar settings of ``optimum`` that differ from ``current`` in the given groups (dotted paths)."""
    out = {}

    def walk(a, b, prefix):
        if isinstance(b, dict):
            for k, v in b.items():
                walk(a.get(k) if isinstance(a, dict) else None, v, f'{prefix}.{k}' if prefix else k)
        elif isinstance(b, (int, float)) and not isinstance(b, bool):
            if not isinstance(a, (int, float)) or isinstance(a, bool) or not math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12):
                out[prefix] = b
    for group in groups:
        walk((current or {}).get(group), (optimum or {}).get(group), group)
    return out


def apply_settings(config, block_settings, groups):
    """The record ``config`` with the block settings written into their groups; ``groups`` maps a block id to a record
    group (or a callable(config, path, value) for a block that needs more than a plain write). Unknown blocks are listed."""
    config = copy.deepcopy(config)
    applied, skipped = [], []
    for block, settings in (block_settings or {}).items():
        target = groups.get(block)
        for path, value in settings.items():
            if target is None:
                skipped.append(f'{block}:{path}')
            elif callable(target):
                target(config, path, value)
                applied.append(f'{block}.{path}')
            else:
                set_path(config.setdefault(target, {}), path, value)
                applied.append(f'{target}.{path}')
    return config, applied, skipped
