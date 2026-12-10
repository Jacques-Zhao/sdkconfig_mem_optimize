# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0
"""Read a customer's sdkconfig, including options that are explicitly off."""

import re
from typing import Dict
from typing import Optional
from typing import Set


_HEADER_VERSION = re.compile(r'ESP-IDF\)\s+v?(\d+\.\d+\.\d+)')
_VERSION_TOKEN = re.compile(r'v?(\d+\.\d+\.\d+)')
_SERIES = re.compile(r'v?(\d+)\.\d+')


def series_of(version: str) -> str:
    """'5.5.4', 'v5.2.3' and 'v6.1.1-dirty' all map to a major series like '5.x' or '6.x'."""
    match = _SERIES.search(version.strip())
    if not match:
        raise ValueError('Not an IDF version: %s' % version)
    return '%s.x' % match.group(1)


def parse_version_token(text: str) -> Optional[str]:
    """First x.y.z in a git describe or version.txt line, without a leading v."""
    if not text:
        return None
    match = _VERSION_TOKEN.search(str(text).strip())
    if not match:
        return None
    return match.group(1)


def version_tuple(version: str):
    token = parse_version_token(version)
    if not token:
        raise ValueError('Not an IDF version: %s' % version)
    return tuple(int(part) for part in token.split('.'))


class SdkConfig(object):
    def __init__(self, version: Optional[str], values: Dict[str, str], unset: Set[str]) -> None:
        self.version = version
        self.values = values
        self.unset = unset

    @property
    def series(self) -> Optional[str]:
        if not self.version:
            return None
        return series_of(self.version)

    @property
    def target(self) -> str:
        return self.raw('CONFIG_IDF_TARGET') or ''

    def raw(self, key: str) -> Optional[str]:
        return self.values.get(key)

    def is_present(self, key: str) -> bool:
        """True when the symbol is set or explicitly not set. Absent means depends failed."""
        return key in self.values or key in self.unset

    def is_y(self, key: str) -> bool:
        return self.values.get(key) == 'y'

    def is_n(self, key: str) -> bool:
        return key in self.unset

    def integer(self, key: str) -> Optional[int]:
        raw = self.values.get(key)
        if raw is None or raw == '':
            return None
        try:
            return int(raw, 0)
        except ValueError:
            return None


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
        return value[1:-1]
    return value


def parse_sdkconfig_text(text: str) -> SdkConfig:
    header = _HEADER_VERSION.search(text)
    version = header.group(1) if header else None
    values: Dict[str, str] = {}
    unset: Set[str] = set()
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith('#') and stripped.endswith(' is not set'):
            name = stripped[1:].strip().rsplit(' ', 3)[0].strip()
            if name.startswith('CONFIG_'):
                unset.add(name)
            continue
        if stripped.startswith('#') or '=' not in stripped:
            continue
        key, value = stripped.split('=', 1)
        if key.startswith('CONFIG_'):
            values[key] = _unquote(value)
    return SdkConfig(version, values, unset)


def parse_sdkconfig(path: str) -> SdkConfig:
    with open(path, 'r', encoding='utf-8', errors='replace') as handle:
        return parse_sdkconfig_text(handle.read())


def normalize_sdkconfig_json(raw_map: Dict) -> Dict[str, str]:
    """Normalize a mem-analyze-sdkconfig.json dict into set CONFIG_* values.

    Keys with None or empty values are omitted (unknown, not explicitly unset).
    """
    values: Dict[str, str] = {}
    for key, value in (raw_map or {}).items():
        if not isinstance(key, str) or not key.startswith('CONFIG_'):
            continue
        if value is None:
            continue
        text = _unquote(str(value))
        if not text:
            continue
        values[key] = text
    return values


def sdkconfig_from_json(raw_map: Dict, version: Optional[str] = None) -> SdkConfig:
    """Build a conservative SdkConfig from mem-analyze-sdkconfig.json (unset is empty)."""
    return SdkConfig(version, normalize_sdkconfig_json(raw_map), set())
