# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0
"""Load memory rules. Patch releases share one series file."""

import os
from typing import Dict
from typing import List
from typing import Optional
from typing import Sequence
from typing import Tuple

import yaml


_RULES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'rules')


def _normalize(value):
    # YAML 1.1 treats bare y/n as booleans. Rules mean the sdkconfig tokens.
    if value is True:
        return 'y'
    if value is False:
        return 'n'
    return value


def _read(path: str) -> List[Dict]:
    with open(path, 'r', encoding='utf-8') as handle:
        loaded = yaml.safe_load(handle) or []
    filename = os.path.basename(path)
    rules = []
    for item in loaded:
        when = item.get('when') or {}
        item['when'] = {key: _normalize(val) for key, val in when.items()}
        if 'suggest' in item:
            item['suggest'] = _normalize(item['suggest'])
        item['rules_file'] = filename
        rules.append(item)
    return rules


def _merge(base: Sequence[Dict], overlay: Sequence[Dict]) -> List[Dict]:
    """Overlay replaces a common rule with the same id and appends new ids."""
    order = [item['id'] for item in base]
    by_id = {item['id']: item for item in base}
    for item in overlay:
        if item['id'] not in by_id:
            order.append(item['id'])
        by_id[item['id']] = item
    return [by_id[key] for key in order]


def load_rules(series: Optional[str], rules_dir: Optional[str] = None) -> Tuple[List[Dict], List[str], List[str]]:
    """Return rules, notes, and the file names that were applied."""
    root = rules_dir or _RULES_DIR
    files = ['common.yaml']
    rules = _read(os.path.join(root, 'common.yaml'))
    if not series:
        return rules, ['未能从 sdkconfig 读出 IDF 版本，只使用 common.yaml。'], files
    overlay_name = '%s.yaml' % series
    overlay_path = os.path.join(root, overlay_name)
    if not os.path.exists(overlay_path):
        return rules, ['没有 %s 专用说明，只使用 common.yaml。' % series], files
    files.append(overlay_name)
    return _merge(rules, _read(overlay_path)), [], files
