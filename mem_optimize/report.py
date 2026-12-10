# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0
"""Match sdkconfig against memory rules and render the report."""

from typing import Dict
from typing import List
from typing import Optional
from typing import Sequence

from mem_optimize.rules import load_rules
from mem_optimize.sdkconfig import SdkConfig
from mem_optimize.sdkconfig import version_tuple


def _cell(text: str) -> str:
    return (text or '—').replace('|', '/').replace('\n', ' ')


def _listed(rule: Dict, key: str, legacy: str) -> List:
    """Scope in YAML wins. A missing scope entry keeps the older top-level field."""
    scope = rule.get('scope') or {}
    if key in scope and scope[key]:
        return list(scope[key])
    return list(rule.get(legacy) or [])


def _matches(sdk: SdkConfig, rule: Dict) -> bool:
    symbol = rule['symbol']
    # 工程没编进这项时，sdkconfig 里既没有赋值也没有 “is not set”。
    if not sdk.is_present(symbol):
        return False
    chips = _listed(rule, 'chips', 'targets')
    if chips and sdk.target not in chips:
        return False
    since = rule.get('since')
    if since and (not sdk.version or version_tuple(sdk.version) < version_tuple(since)):
        return False
    for key in _listed(rule, 'requires', 'requires'):
        if not sdk.is_y(key):
            return False
    for key in _listed(rule, 'unless', 'unless'):
        if sdk.is_y(key):
            return False
    condition = rule.get('when') or {}
    if 'equals' in condition:
        expected = condition['equals']
        if expected == 'y':
            return sdk.is_y(symbol)
        if expected == 'n':
            return sdk.is_n(symbol)
        current = sdk.integer(symbol)
        if isinstance(expected, int) and current is not None:
            return current == expected
        return sdk.raw(symbol) == str(expected)
    if 'above' in condition:
        current = sdk.integer(symbol)
        return current is not None and current > int(condition['above'])
    if 'below' in condition:
        current = sdk.integer(symbol)
        return current is not None and current < int(condition['below'])
    return False


def _estimate(sdk: SdkConfig, rule: Dict) -> Optional[int]:
    saving = rule.get('saving') or {}
    if 'per_unit_from' in saving:
        current = sdk.integer(rule['symbol'])
        unit = sdk.integer(saving['per_unit_from'])
        if current is None or unit is None:
            return None
        return (current - int(rule['suggest'])) * unit
    if 'per_unit' in saving:
        current = sdk.integer(rule['symbol'])
        if current is None:
            return None
        unit = int(saving['per_unit'])
        if saving.get('peak'):
            return current * unit
        return (current - int(rule['suggest'])) * unit
    if 'times' in saving:
        other = sdk.integer(saving['times'])
        if other is None:
            return None
        return other * int(saving.get('unit', 1))
    for key in ('min_bytes', 'max_bytes', 'about_bytes'):
        if key in saving:
            return int(saving[key])
    return None


def _saving_text(sdk: SdkConfig, rule: Dict, amount: Optional[int]) -> str:
    if amount is None:
        return '—'
    saving = rule.get('saving') or {}
    if 'per_unit_from' in saving:
        unit = sdk.integer(saving['per_unit_from'])
        delta = sdk.integer(rule['symbol']) - int(rule['suggest'])
        text = '约 %d 字节（%d × %d）' % (amount, delta, unit)
    elif 'per_unit' in saving and saving.get('peak'):
        current = sdk.integer(rule['symbol'])
        text = '最多约 %d 字节（%d × %d）' % (amount, current, int(saving['per_unit']))
    elif 'per_unit' in saving:
        delta = sdk.integer(rule['symbol']) - int(rule['suggest'])
        text = '约 %d 字节（%d × %d）' % (amount, delta, int(saving['per_unit']))
    elif 'min_bytes' in saving:
        text = '约 %d 字节以上' % amount
    elif 'max_bytes' in saving:
        text = '最多约 %d 字节' % amount
    else:
        text = '约 %d 字节' % amount
    return text


def _current(sdk: SdkConfig, rule: Dict) -> str:
    choice = rule.get('current_choice') or {}
    if choice:
        for symbol, label in choice.items():
            if sdk.is_y(symbol):
                return str(label)
        return '—'
    names = rule.get('current_names') or {}
    if names:
        value = sdk.integer(rule['symbol'])
        if value is None:
            return '—'
        return str(names.get(value) or names.get(str(value)) or value)
    symbol = rule['symbol']
    if sdk.is_y(symbol):
        return 'y'
    if sdk.is_n(symbol):
        return 'n'
    raw = sdk.raw(symbol)
    return raw if raw is not None else '—'


def _suggest(rule: Dict) -> str:
    value = rule.get('suggest')
    if isinstance(value, int):
        return str(value)
    return str(value)


_PRIORITIES = ('推荐', '按需', '谨慎')
_MODULES = (
    'Wi-Fi', 'lwIP', 'mbedTLS', 'FLASH SUSPEND', 'PSRAM', '任务栈', '以太网', '缓存',
    '蓝牙', 'OpenThread', '事件', 'libc', '控制台', '系统', '编译',
)


def _priority(rule: Dict) -> str:
    value = rule.get('priority') or '按需'
    if value in _PRIORITIES:
        return value
    return '按需'


def _module(rule: Dict) -> str:
    return rule.get('module') or '其他'


def _saving_kind(rule: Dict, amount: Optional[int]) -> str:
    if amount is None:
        return 'none'
    saving = rule.get('saving') or {}
    if 'per_unit' in saving and saving.get('peak'):
        return 'peak'
    if 'per_unit_from' in saving or 'per_unit' in saving:
        return 'per_unit'
    if 'min_bytes' in saving:
        return 'min'
    if 'max_bytes' in saving:
        return 'max'
    if 'about_bytes' in saving or 'times' in saving:
        return 'about'
    return 'none'


def evaluate(sdk: SdkConfig, rules: Sequence[Dict], json_only: bool = False) -> List[Dict]:
    rows = []
    for index, rule in enumerate(rules):
        if json_only:
            condition = rule.get('when') or {}
            if condition.get('equals') == 'n':
                continue
            if _listed(rule, 'unless', 'unless'):
                continue
        if not _matches(sdk, rule):
            continue
        amount = _estimate(sdk, rule)
        rules_file = rule.get('rules_file') or 'common.yaml'
        rule_id = rule.get('id') or ''
        saving = rule.get('saving') or {}
        rows.append({
            'id': rule_id,
            'rules_file': rules_file,
            'rule_ref': 'mem_optimize/rules/%s#%s' % (rules_file, rule_id) if rule_id else '',
            'source': rule.get('source') or '',
            'saving_note': saving.get('note') or '',
            'bytes_kind': _saving_kind(rule, amount),
            'symbol': rule['symbol'],
            'current': _current(sdk, rule),
            'suggest': _suggest(rule),
            'saving': _saving_text(sdk, rule, amount),
            'bytes': amount,
            'memory': rule.get('memory') or '—',
            'impact': rule.get('impact') or '',
            'priority': _priority(rule),
            'module': _module(rule),
            'order': index,
            'first': bool(rule.get('first')),
        })
    return rows


def _sort_rows(rows: Sequence[Dict]) -> List[Dict]:
    lead = [row for row in rows if row.get('first')]
    rest = [row for row in rows if not row.get('first')]
    lead.sort(key=lambda item: item['order'])
    quantified = [row for row in rest if row['bytes'] is not None]
    qualitative = [row for row in rest if row['bytes'] is None]
    quantified.sort(key=lambda item: (-item['bytes'], item['symbol']))
    qualitative.sort(key=lambda item: item['order'])
    return lead + quantified + qualitative


def _section_notes(rules: Sequence[Dict], module: str) -> List[str]:
    notes = []
    for rule in rules:
        note = rule.get('section_note')
        if note and _module(rule) == module and note not in notes:
            notes.append(note)
    return notes


def _table(rows: Sequence[Dict]) -> List[str]:
    lines = [
        '| 配置项 | 当前值 | 建议 | 大约可省 | 内存类型 | 影响 |',
        '| --- | --- | --- | --- | --- | --- |',
    ]
    for row in rows:
        lines.append('| %s | %s | %s | %s | %s | %s |' % (
            _cell(row['symbol']),
            _cell(row['current']),
            _cell(row['suggest']),
            _cell(row['saving']),
            _cell(row['memory']),
            _cell(row['impact']),
        ))
    return lines


def render_config(sdk: SdkConfig, rules: Optional[Sequence[Dict]] = None, notes: Optional[Sequence[str]] = None, files: Optional[Sequence[str]] = None) -> str:
    if rules is None:
        rules, notes, files = load_rules(sdk.series)
    lines = ['# 内存配置优化', '']
    if sdk.version:
        lines.append('- IDF：%s（系列 %s）' % (sdk.version, sdk.series))
    else:
        lines.append('- IDF：未知')
    lines.append('- 芯片：%s' % (sdk.target or '未知'))
    lines.append('- 规则：%s' % ' + '.join(files or []))
    for note in notes or []:
        lines.append('- 说明：%s' % note)
    lines.append('')
    lines.append('按优先级分成三段：推荐优化、按需优化、谨慎优化。')
    lines.append('有数字的项在各自的表里按大约可省从大到小排。不同内存类型的数字不能加在一起。')
    lines.append('')
    rows = evaluate(sdk, rules)
    if not rows:
        lines.append('没有命中可优化的配置项。')
        lines.append('')
        return '\n'.join(lines)
    grouped = {name: [] for name in _PRIORITIES}
    for row in rows:
        grouped[row['priority']].append(row)
    if grouped['推荐']:
        lines.append('## 推荐优化')
        lines.append('')
        lines.extend(_table(_sort_rows(grouped['推荐'])))
        lines.append('')
    if grouped['按需']:
        lines.append('## 按需优化')
        lines.append('')
        by_module = {}
        for row in grouped['按需']:
            by_module.setdefault(row['module'], []).append(row)
        known = [name for name in _MODULES if name in by_module]
        rest = [name for name in by_module if name not in _MODULES]
        for name in known + rest:
            lines.append('### %s' % name)
            lines.append('')
            for note in _section_notes(rules, name):
                lines.append(note)
                lines.append('')
            lines.extend(_table(_sort_rows(by_module[name])))
            lines.append('')
    if grouped['谨慎']:
        lines.append('## 谨慎优化')
        lines.append('')
        lines.extend(_table(_sort_rows(grouped['谨慎'])))
        lines.append('')
    return '\n'.join(lines)
