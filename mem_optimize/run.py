# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0
"""Write build/mem-optimize-config.md from a project's sdkconfig."""

import json
import os

from mem_optimize.kconfig import filter_rules
from mem_optimize.report import render_config
from mem_optimize.rules import load_rules
from mem_optimize.sdkconfig import parse_sdkconfig
from mem_optimize.sdkconfig import parse_version_token
from mem_optimize.sdkconfig import series_of


class MemOptimizeError(RuntimeError):
    pass


def _idf_version(idf_path: str):
    path = os.path.join(idf_path, 'version.txt')
    if not os.path.exists(path):
        return None
    with open(path, 'r', encoding='utf-8', errors='replace') as handle:
        return parse_version_token(handle.readline())


def run(project_dir, build_dir=None, idf_path=None, check_kconfig=True):
    """Read sdkconfig and write the optimization report. Does not open a serial port."""
    project_dir = os.path.abspath(project_dir)
    revision = None
    if os.path.isfile(project_dir):
        sdk_path = project_dir
        build_dir = os.path.abspath(build_dir or os.path.dirname(sdk_path))
    else:
        build_dir = os.path.abspath(build_dir or os.path.join(project_dir, 'build'))
        sdk_path = os.path.join(project_dir, 'sdkconfig')
        desc_path = os.path.join(build_dir, 'project_description.json')
        if os.path.exists(desc_path):
            with open(desc_path, 'r', encoding='utf-8') as handle:
                description = json.load(handle)
            sdk_path = description.get('config_file') or sdk_path
            revision = description.get('git_revision') or description.get('idf_ver')
    if not os.path.exists(sdk_path):
        raise MemOptimizeError('sdkconfig not found: %s' % sdk_path)

    sdk = parse_sdkconfig(sdk_path)
    rules, notes, files = load_rules(sdk.series)
    if revision and sdk.version:
        revised = parse_version_token(revision)
        if revised and series_of(revised) != sdk.series:
            notes.append(
                'sdkconfig 是 %s，build/project_description.json 的 git_revision 是 %s。按 sdkconfig 选择规则。'
                % (sdk.version, revision)
            )
    if check_kconfig:
        idf_path = idf_path or os.environ.get('IDF_PATH')
        if idf_path and os.path.isdir(idf_path):
            idf_version = _idf_version(idf_path)
            if idf_version and sdk.series and series_of(idf_version) == sdk.series:
                rules, missing = filter_rules(rules, idf_path)
                if missing:
                    notes.append('以下规则在当前 IDF 源码里找不到符号，已跳过：%s' % '、'.join(missing))
            elif idf_version and sdk.series and series_of(idf_version) != sdk.series:
                notes.append(
                    '当前 IDF_PATH 是 %s，与 sdkconfig 的 %s 不一致，未用这份源码校验符号。'
                    % (idf_version, sdk.series)
                )

    text = render_config(sdk, rules, notes, files)
    os.makedirs(build_dir, exist_ok=True)
    path = os.path.join(build_dir, 'mem-optimize-config.md')
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(text)
    print('mem-optimize: wrote %s' % path)
    return path
