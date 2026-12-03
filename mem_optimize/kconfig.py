# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0
"""Check rule symbols against an IDF tree. This does not evaluate Kconfig."""

import os
import re
from typing import Dict
from typing import List
from typing import Sequence
from typing import Set
from typing import Tuple


_CONFIG = re.compile(r'^\s*config\s+([A-Za-z0-9_]+)\s*$')
_SKIP_DIRS = {'.git', 'build', 'managed_components'}


def kconfig_symbols(idf_path: str) -> Set[str]:
    found = set()
    for dirpath, dirnames, filenames in os.walk(idf_path):
        dirnames[:] = [name for name in dirnames if name not in _SKIP_DIRS]
        for filename in filenames:
            if filename != 'Kconfig' and not filename.startswith('Kconfig'):
                continue
            path = os.path.join(dirpath, filename)
            with open(path, 'r', encoding='utf-8', errors='replace') as handle:
                for line in handle:
                    match = _CONFIG.match(line)
                    if match:
                        found.add(match.group(1))
    return found


def filter_rules(rules: Sequence[Dict], idf_path: str) -> Tuple[List[Dict], List[str]]:
    """Drop rules whose symbol is not declared in this IDF checkout."""
    symbols = kconfig_symbols(idf_path)
    kept = []
    missing = []
    for rule in rules:
        symbol = rule['symbol']
        name = symbol[len('CONFIG_'):] if symbol.startswith('CONFIG_') else symbol
        if name in symbols:
            kept.append(rule)
        else:
            missing.append(symbol)
    return kept, missing
