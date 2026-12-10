#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0
"""Report sdkconfig options that can reduce RAM. Does not open a serial port."""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mem_optimize.run import MemOptimizeError  # noqa: E402
from mem_optimize.run import run  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        'project', nargs='?', default='.',
        help='ESP-IDF 工程目录，或一个 sdkconfig 文件',
    )
    parser.add_argument('-B', '--build-dir', help='Build directory (default: <project>/build)')
    parser.add_argument('--idf', help='IDF checkout used to check that rule symbols still exist')
    parser.add_argument('--no-kconfig-check', action='store_true', help='Do not scan IDF Kconfig for stale symbols')
    args = parser.parse_args()
    try:
        run(args.project, args.build_dir, args.idf, check_kconfig=not args.no_kconfig_check)
    except MemOptimizeError as exc:
        sys.stderr.write('mem-optimize: %s\n' % exc)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
