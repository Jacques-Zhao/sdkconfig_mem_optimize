# SPDX-FileCopyrightText: 2026 Espressif Systems (Shanghai) CO LTD
# SPDX-License-Identifier: Apache-2.0
import json
import os
import sys
import tempfile
import textwrap
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from mem_optimize.kconfig import filter_rules
from mem_optimize.rules import load_rules
from mem_optimize.run import run
from mem_optimize.sdkconfig import parse_sdkconfig_text
from mem_optimize.sdkconfig import series_of
from mem_optimize.report import render_config


def _header(version, body):
    return (
        '#\n'
        '# Automatically generated file. DO NOT EDIT.\n'
        '# Espressif IoT Development Framework (ESP-IDF) %s Project Configuration\n'
        '#\n'
        '%s'
    ) % (version, body)


def _rule(**overrides):
    rule = {
        'id': 'sample',
        'symbol': 'CONFIG_SAMPLE',
        'when': {'equals': 'y'},
        'suggest': 'n',
        'memory': 'IRAM',
        'saving': {'about_bytes': 100, 'note': '样例'},
        'impact': '样例影响',
        'source': 'Kconfig SAMPLE',
    }
    rule.update(overrides)
    return rule


class SdkconfigTest(unittest.TestCase):
    def test_unset_is_distinct_from_absent(self) -> None:
        sdk = parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            CONFIG_SAMPLE=y
            # CONFIG_OTHER is not set
            # a comment
        ''')))
        self.assertEqual(sdk.version, '5.5.4')
        self.assertEqual(sdk.series, '5.x')
        self.assertEqual(sdk.target, 'esp32c5')
        self.assertTrue(sdk.is_y('CONFIG_SAMPLE'))
        self.assertTrue(sdk.is_n('CONFIG_OTHER'))
        self.assertTrue(sdk.is_present('CONFIG_OTHER'))
        self.assertFalse(sdk.is_present('CONFIG_MISSING'))

    def test_series_groups_patch_releases(self) -> None:
        self.assertEqual(series_of('5.5.3'), '5.x')
        self.assertEqual(series_of('5.2.4'), '5.x')
        self.assertEqual(series_of('v6.1.1'), '6.x')
        self.assertEqual(parse_sdkconfig_text(_header('v5.5.3', '')).version, '5.5.3')


class RuleFileTest(unittest.TestCase):
    def test_patch_versions_share_a_series_file(self) -> None:
        left, left_notes, left_files = load_rules('5.x')
        right, right_notes, right_files = load_rules('5.x')
        self.assertEqual([item['id'] for item in left], [item['id'] for item in right])
        self.assertEqual(left_files, ['common.yaml', '5.x.yaml'])
        self.assertEqual(left_notes, [])
        self.assertEqual(right_notes, [])
        self.assertEqual(right_files, left_files)

    def test_series_files_differ(self) -> None:
        v5 = {item['id'] for item in load_rules('5.x')[0]}
        v6 = {item['id'] for item in load_rules('6.x')[0]}
        self.assertIn('freertos_place_in_flash', v5)
        self.assertNotIn('freertos_place_in_flash', v6)
        self.assertIn('ringbuf_in_iram', v6)
        self.assertNotIn('ringbuf_in_iram', v5)
        self.assertIn('wifi_rx_iram', v5)
        self.assertIn('wifi_rx_iram', v6)

    def test_unknown_series_uses_common_only(self) -> None:
        rules, notes, files = load_rules('4.x')
        self.assertEqual(files, ['common.yaml'])
        self.assertTrue(any('4.x' in note for note in notes))
        self.assertIn('wifi_rx_iram', {item['id'] for item in rules})
        self.assertNotIn('freertos_place_in_flash', {item['id'] for item in rules})

    def test_overlay_replaces_same_id(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            with open(os.path.join(root, 'common.yaml'), 'w', encoding='utf-8') as handle:
                handle.write(textwrap.dedent('''\
                    - id: wifi_rx_iram
                      symbol: CONFIG_ESP_WIFI_RX_IRAM_OPT
                      when: {equals: "y"}
                      suggest: "n"
                      memory: IRAM
                      saving: {min_bytes: 1, note: old}
                      impact: old
                      source: old
                '''))
            with open(os.path.join(root, '5.x.yaml'), 'w', encoding='utf-8') as handle:
                handle.write(textwrap.dedent('''\
                    - id: wifi_rx_iram
                      symbol: CONFIG_ESP_WIFI_RX_IRAM_OPT
                      when: {equals: "y"}
                      suggest: "n"
                      memory: IRAM
                      saving: {min_bytes: 2, note: new}
                      impact: new
                      source: new
                '''))
            rules, notes, files = load_rules('5.x', root)
        self.assertEqual(notes, [])
        self.assertEqual(files, ['common.yaml', '5.x.yaml'])
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]['saving']['min_bytes'], 2)


class ReportTest(unittest.TestCase):
    def test_quantified_wifi_rx_and_qualitative_follow(self) -> None:
        sdk = parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            CONFIG_ESP_WIFI_RX_IRAM_OPT=y
            CONFIG_ESP_WIFI_SOFTAP_SUPPORT=y
        ''')))
        text = render_config(sdk)
        self.assertIn('系列 5.x', text)
        self.assertIn('esp32c5', text)
        self.assertIn('common.yaml + 5.x.yaml', text)
        self.assertNotIn('可估算', text)
        self.assertNotIn('只能定性', text)
        self.assertNotIn('依据', text)
        self.assertLess(text.index('## 推荐优化'), text.index('## 按需优化'))
        self.assertLess(text.index('CONFIG_ESP_WIFI_RX_IRAM_OPT'), text.index('CONFIG_ESP_WIFI_SOFTAP_SUPPORT'))
        self.assertIn('### Wi-Fi', text)
        self.assertIn('约 10564 字节', text)
        self.assertNotIn('以上', text)
        self.assertNotIn('合计', text)
        self.assertNotIn('总共', text)

    def test_heap_in_flash_stays_when_spi_master_isr_is_on(self) -> None:
        sdk = parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            # CONFIG_HEAP_PLACE_FUNCTION_INTO_FLASH is not set
            CONFIG_SPI_MASTER_ISR_IN_IRAM=y
            CONFIG_SPI_SLAVE_ISR_IN_IRAM=y
        ''')))
        text = render_config(sdk)
        self.assertIn('CONFIG_HEAP_PLACE_FUNCTION_INTO_FLASH', text)
        self.assertNotIn('| CONFIG_SPI_MASTER_ISR_IN_IRAM |', text)
        self.assertNotIn('| CONFIG_SPI_SLAVE_ISR_IN_IRAM |', text)
        self.assertNotIn('没有给出', text)

    def test_pm_sleep_func_in_iram_is_recommended_off(self) -> None:
        sdk = parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            CONFIG_PM_SLEEP_FUNC_IN_IRAM=y
        ''')))
        text = render_config(sdk)
        self.assertIn('## 推荐优化', text)
        self.assertIn('| CONFIG_PM_SLEEP_FUNC_IN_IRAM | y | n | 约 9986 字节 | IRAM |', text)

    def test_psram_prefer_options_and_alwaysinternal_threshold(self) -> None:
        enabled = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32s3"
            CONFIG_SPIRAM=y
            CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL=16384
            # CONFIG_SPIRAM_TRY_ALLOCATE_WIFI_LWIP is not set
            # CONFIG_SPIRAM_ALLOW_BSS_SEG_EXTERNAL_MEMORY is not set
            # CONFIG_MBEDTLS_EXTERNAL_MEM_ALLOC is not set
            # CONFIG_BT_NIMBLE_MEM_ALLOC_MODE_EXTERNAL is not set
            # CONFIG_NVS_ALLOCATE_CACHE_IN_SPIRAM is not set
        '''))))
        self.assertIn('### PSRAM', enabled)
        section = enabled.split('### PSRAM\n', 1)[1].split('\n### ', 1)[0].split('\n## ', 1)[0]
        self.assertIn('| CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL | 16384 | 4096 |', section)
        for symbol in (
            'CONFIG_SPIRAM_TRY_ALLOCATE_WIFI_LWIP',
            'CONFIG_SPIRAM_ALLOW_BSS_SEG_EXTERNAL_MEMORY',
            'CONFIG_MBEDTLS_EXTERNAL_MEM_ALLOC',
            'CONFIG_BT_NIMBLE_MEM_ALLOC_MODE_EXTERNAL',
            'CONFIG_NVS_ALLOCATE_CACHE_IN_SPIRAM',
        ):
            self.assertIn(symbol, section)
        at_threshold = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32s3"
            CONFIG_SPIRAM=y
            CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL=4096
        '''))))
        self.assertNotIn('CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL', at_threshold)
        no_psram = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32s3"
            # CONFIG_SPIRAM is not set
            CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL=16384
            # CONFIG_SPIRAM_TRY_ALLOCATE_WIFI_LWIP is not set
        '''))))
        self.assertNotIn('### PSRAM', no_psram)
        self.assertNotIn('CONFIG_SPIRAM_MALLOC_ALWAYSINTERNAL', no_psram)

    def test_absent_symbol_is_skipped(self) -> None:
        sdk = parse_sdkconfig_text(_header('5.5.4', 'CONFIG_IDF_TARGET="esp32c5"\n'))
        text = render_config(sdk)
        self.assertNotIn('CONFIG_ESP_WIFI_RX_IRAM_OPT', text)

    def test_static_rx_can_drop_from_the_default_to_six(self) -> None:
        floor = parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            CONFIG_ESP_WIFI_STATIC_RX_BUFFER_NUM=6
        ''')))
        default = parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            CONFIG_ESP_WIFI_STATIC_RX_BUFFER_NUM=10
        ''')))
        high = parse_sdkconfig_text(_header('5.5.3', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            CONFIG_ESP_WIFI_STATIC_RX_BUFFER_NUM=16
        ''')))
        self.assertNotIn('CONFIG_ESP_WIFI_STATIC_RX_BUFFER_NUM', render_config(floor))
        default_text = render_config(default)
        self.assertIn('6400', default_text)
        self.assertIn('4 × 1600', default_text)
        high_text = render_config(high)
        self.assertIn('16000', high_text)
        self.assertIn('10 × 1600', high_text)

    def test_lwip_and_mbedtls_ram_options(self) -> None:
        sdk = parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            CONFIG_LWIP_IPV6=y
            CONFIG_LWIP_IPV4=y
            CONFIG_LWIP_MAX_SOCKETS=10
            CONFIG_LWIP_TCPIP_RECVMBOX_SIZE=32
            CONFIG_LWIP_TCP_RECVMBOX_SIZE=6
            CONFIG_LWIP_TCP_ACCEPTMBOX_SIZE=6
            CONFIG_LWIP_TCP_MSL=60000
            CONFIG_LWIP_TCP_FIN_WAIT_TIMEOUT=20000
            CONFIG_ESP_WIFI_MGMT_SBUF_NUM=32
            CONFIG_ESP_WIFI_RX_MGMT_BUF_NUM_DEF=10
            CONFIG_ESP_WIFI_STATIC_RX_MGMT_BUFFER=y
            CONFIG_ESP_WIFI_ENABLE_WPA3_SAE=y
            CONFIG_MBEDTLS_SSL_KEEP_PEER_CERTIFICATE=y
            # CONFIG_MBEDTLS_DYNAMIC_BUFFER is not set
        ''')))
        text = render_config(sdk)
        self.assertIn('CONFIG_LWIP_IPV6', text)
        self.assertIn('7168', text)
        self.assertIn('CONFIG_LWIP_IPV4', text)
        self.assertIn('6144', text)
        self.assertIn('CONFIG_LWIP_MAX_SOCKETS', text)
        self.assertNotIn('CONFIG_LWIP_TCP_RECVMBOX_SIZE', text)
        for symbol in (
            'CONFIG_LWIP_TCPIP_RECVMBOX_SIZE',
            'CONFIG_LWIP_TCP_ACCEPTMBOX_SIZE',
            'CONFIG_LWIP_TCP_MSL',
            'CONFIG_LWIP_TCP_FIN_WAIT_TIMEOUT',
            'CONFIG_ESP_WIFI_MGMT_SBUF_NUM',
            'CONFIG_ESP_WIFI_RX_MGMT_BUF_NUM_DEF',
            'CONFIG_ESP_WIFI_ENABLE_WPA3_SAE',
        ):
            self.assertNotIn(symbol, text)
        self.assertIn('CONFIG_MBEDTLS_SSL_KEEP_PEER_CERTIFICATE', text)
        self.assertIn('4096', text)
        self.assertLess(text.index('## 推荐优化'), text.index('| CONFIG_MBEDTLS_DYNAMIC_BUFFER |'))
        self.assertLess(text.index('| CONFIG_MBEDTLS_DYNAMIC_BUFFER |'), text.index('## 按需优化'))
        self.assertIn('20183', text)
        self.assertNotIn('CONFIG_MBEDTLS_DYNAMIC_FREE_CONFIG_DATA', text)

    def test_dynamic_rx_lists_the_documented_peak(self) -> None:
        sdk = parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            CONFIG_ESP_WIFI_DYNAMIC_RX_BUFFER_NUM=32
            CONFIG_ESP_WIFI_DYNAMIC_TX_BUFFER_NUM=32
        ''')))
        text = render_config(sdk)
        self.assertIn('CONFIG_ESP_WIFI_DYNAMIC_RX_BUFFER_NUM', text)
        self.assertIn('CONFIG_ESP_WIFI_DYNAMIC_TX_BUFFER_NUM', text)
        self.assertIn('51200', text)
        self.assertIn('32 × 1600', text)

    def test_patch_reports_share_hits(self) -> None:
        body = 'CONFIG_IDF_TARGET="esp32c5"\nCONFIG_ESP_WIFI_RX_IRAM_OPT=y\n'
        left = render_config(parse_sdkconfig_text(_header('5.5.3', body)))
        right = render_config(parse_sdkconfig_text(_header('5.5.4', body)))
        marker = '| 配置项 |'
        self.assertEqual(left.split(marker, 1)[1], right.split(marker, 1)[1])

    def test_target_limits_phy_rule(self) -> None:
        body = 'CONFIG_ESP_PHY_IRAM_OPT=y\n'
        c5 = render_config(parse_sdkconfig_text(_header('5.5.4', 'CONFIG_IDF_TARGET="esp32c5"\n' + body)))
        c2 = render_config(parse_sdkconfig_text(_header('5.5.4', 'CONFIG_IDF_TARGET="esp32c2"\n' + body)))
        self.assertNotIn('CONFIG_ESP_PHY_IRAM_OPT', c5)
        self.assertIn('CONFIG_ESP_PHY_IRAM_OPT', c2)
        self.assertIn('1126', c2)

    def test_scope_ignores_other_chip_and_absent_symbol(self) -> None:
        rule = _rule(
            symbol='CONFIG_ESP_PHY_IRAM_OPT',
            scope={'chips': ['esp32c2']},
        )
        other = parse_sdkconfig_text(_header('5.5.4', 'CONFIG_IDF_TARGET="esp32c5"\nCONFIG_ESP_PHY_IRAM_OPT=y\n'))
        missing = parse_sdkconfig_text(_header('5.5.4', 'CONFIG_IDF_TARGET="esp32c2"\n'))
        match = parse_sdkconfig_text(_header('5.5.4', 'CONFIG_IDF_TARGET="esp32c2"\nCONFIG_ESP_PHY_IRAM_OPT=y\n'))
        self.assertNotIn('CONFIG_ESP_PHY_IRAM_OPT', render_config(other, [rule], [], ['common.yaml']))
        self.assertNotIn('CONFIG_ESP_PHY_IRAM_OPT', render_config(missing, [rule], [], ['common.yaml']))
        self.assertIn('CONFIG_ESP_PHY_IRAM_OPT', render_config(match, [rule], [], ['common.yaml']))

    def test_chip_scoped_catalog_stays_out_of_other_targets(self) -> None:
        shared = textwrap.dedent('''\
            CONFIG_ESP32_REV_MIN=0
            CONFIG_SPIRAM=y
            CONFIG_ETH_DMA_RX_BUFFER_NUM=16
            CONFIG_ETH_DMA_BUFFER_SIZE=512
            CONFIG_SPIRAM_CACHE_LIBJMP_IN_IRAM=y
            CONFIG_ESP32S3_INSTRUCTION_CACHE_32KB=y
        ''')
        c5 = render_config(parse_sdkconfig_text(_header('5.5.4', 'CONFIG_IDF_TARGET="esp32c5"\n' + shared)))
        esp32 = render_config(parse_sdkconfig_text(_header('5.5.4', 'CONFIG_IDF_TARGET="esp32"\n' + shared)))
        for symbol in (
            'CONFIG_ESP32_REV_MIN',
            'CONFIG_ETH_DMA_RX_BUFFER_NUM',
            'CONFIG_SPIRAM_CACHE_LIBJMP_IN_IRAM',
            'CONFIG_ESP32S3_INSTRUCTION_CACHE_32KB',
        ):
            self.assertNotIn(symbol, c5)
        self.assertIn('CONFIG_ESP32_REV_MIN', esp32)
        self.assertIn('10240', esp32)
        self.assertIn('CONFIG_ETH_DMA_RX_BUFFER_NUM', esp32)
        self.assertIn('3072', esp32)
        self.assertIn('6 × 512', esp32)
        self.assertIn('CONFIG_SPIRAM_CACHE_LIBJMP_IN_IRAM', esp32)
        self.assertNotIn('CONFIG_ESP32S3_INSTRUCTION_CACHE_32KB', esp32)
        no_psram = render_config(parse_sdkconfig_text(_header(
            '5.5.4', 'CONFIG_IDF_TARGET="esp32"\nCONFIG_ESP32_REV_MIN=0\n# CONFIG_SPIRAM is not set\n')))
        self.assertNotIn('CONFIG_ESP32_REV_MIN', no_psram)

    def test_sections_follow_priority_and_module(self) -> None:
        sdk = parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            CONFIG_ESP_WIFI_IRAM_OPT=y
            CONFIG_ESP_WIFI_STATIC_RX_BUFFER_NUM=10
            CONFIG_LWIP_IPV6=y
            # CONFIG_SPI_FLASH_AUTO_SUSPEND is not set
            # CONFIG_SPI_FLASH_ROM_IMPL is not set
            # CONFIG_HAL_ASSERTION_DISABLE is not set
        ''')))
        text = render_config(sdk)
        self.assertIn('# 内存配置优化', text)
        self.assertIn('## 推荐优化', text)
        self.assertIn('## 按需优化', text)
        self.assertIn('## 谨慎优化', text)
        self.assertIn('### Wi-Fi', text)
        self.assertIn('### lwIP', text)
        self.assertIn('### FLASH SUSPEND', text)
        recommend, rest = text.split('\n## 按需优化\n', 1)
        optional, caution = rest.split('\n## 谨慎优化\n', 1)
        self.assertIn('CONFIG_ESP_WIFI_IRAM_OPT', recommend)
        self.assertIn('CONFIG_SPI_FLASH_ROM_IMPL', recommend)
        self.assertNotIn('CONFIG_SPI_FLASH_AUTO_SUSPEND', recommend)
        self.assertNotIn('CONFIG_HAL_ASSERTION_DISABLE', recommend)
        self.assertLess(optional.index('### Wi-Fi'), optional.index('### lwIP'))
        self.assertLess(optional.index('### lwIP'), optional.index('### FLASH SUSPEND'))
        self.assertIn('CONFIG_ESP_WIFI_STATIC_RX_BUFFER_NUM', optional.split('### lwIP', 1)[0])
        self.assertIn('CONFIG_LWIP_IPV6', optional.split('### FLASH SUSPEND', 1)[0])
        self.assertIn('CONFIG_SPI_FLASH_AUTO_SUSPEND', optional.split('### FLASH SUSPEND', 1)[1])
        self.assertNotIn('CONFIG_SPI_FLASH_PLACE_FUNCTIONS_IN_IRAM', text)
        self.assertIn('CONFIG_HAL_ASSERTION_DISABLE', caution)
        self.assertNotIn('CONFIG_ESP_WIFI_IRAM_OPT', caution)

    def test_flash_suspend_unlocks_iram_options(self) -> None:
        locked = parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            # CONFIG_SPI_FLASH_AUTO_SUSPEND is not set
            CONFIG_SPI_FLASH_PLACE_FUNCTIONS_IN_IRAM=y
            CONFIG_ESP_SYSTEM_IN_IRAM=y
        ''')))
        locked_text = render_config(locked)
        section = locked_text.split('### FLASH SUSPEND\n', 1)[1].split('\n## ', 1)[0]
        self.assertIn('请先联系乐鑫', section)
        self.assertLess(section.index('请先联系乐鑫'), section.index('| 配置项 |'))
        self.assertLess(
            section.index('| CONFIG_SPI_FLASH_AUTO_SUSPEND |'),
            section.index('CONFIG_SPI_FLASH_PLACE_FUNCTIONS_IN_IRAM'),
        )
        self.assertIn('下面这些配置都要先打开此项', section)
        self.assertIn('CONFIG_ESP_SYSTEM_IN_IRAM', section)
        xtensa = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32"
            # CONFIG_SPI_FLASH_AUTO_SUSPEND is not set
            CONFIG_SPI_FLASH_PLACE_FUNCTIONS_IN_IRAM=y
        '''))))
        psram = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            CONFIG_SPIRAM=y
            # CONFIG_SPI_FLASH_AUTO_SUSPEND is not set
            CONFIG_SPI_FLASH_PLACE_FUNCTIONS_IN_IRAM=y
        '''))))
        self.assertNotIn('FLASH SUSPEND', xtensa)
        self.assertNotIn('CONFIG_SPI_FLASH_PLACE_FUNCTIONS_IN_IRAM', xtensa)
        self.assertNotIn('FLASH SUSPEND', psram)
        self.assertNotIn('CONFIG_SPI_FLASH_PLACE_FUNCTIONS_IN_IRAM', psram)
        self.assertNotIn('CONFIG_ESP_SYSTEM_IN_IRAM', psram)
        opened = parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            CONFIG_SPI_FLASH_AUTO_SUSPEND=y
            CONFIG_SPI_FLASH_PLACE_FUNCTIONS_IN_IRAM=y
            # CONFIG_FREERTOS_PLACE_ISR_FUNCTIONS_INTO_FLASH is not set
            CONFIG_FREERTOS_PLACE_FUNCTIONS_INTO_FLASH=y
            CONFIG_ESP_SYSTEM_IN_IRAM=y
            CONFIG_ESP_TIMER_IN_IRAM=y
            CONFIG_ESP_INTR_IN_IRAM=y
            CONFIG_LIBC_MISC_IN_IRAM=y
            CONFIG_LOG_IN_IRAM=y
            CONFIG_ESP_ROM_PRINT_IN_IRAM=y
            CONFIG_RTC_CLK_FUNC_IN_IRAM=y
            CONFIG_RTC_TIME_FUNC_IN_IRAM=y
            CONFIG_ESP_PERIPH_CTRL_FUNC_IN_IRAM=y
            CONFIG_ESP_REGI2C_CTRL_FUNC_IN_IRAM=y
        ''')))
        text = render_config(opened)
        section = text.split('### FLASH SUSPEND\n', 1)[1].split('\n## ', 1)[0]
        self.assertNotIn('| CONFIG_SPI_FLASH_AUTO_SUSPEND |', section)
        symbols = [
            'CONFIG_SPI_FLASH_PLACE_FUNCTIONS_IN_IRAM',
            'CONFIG_FREERTOS_PLACE_ISR_FUNCTIONS_INTO_FLASH',
            'CONFIG_RTC_CLK_FUNC_IN_IRAM',
            'CONFIG_ESP_TIMER_IN_IRAM',
            'CONFIG_RTC_TIME_FUNC_IN_IRAM',
            'CONFIG_ESP_REGI2C_CTRL_FUNC_IN_IRAM',
            'CONFIG_ESP_INTR_IN_IRAM',
            'CONFIG_ESP_SYSTEM_IN_IRAM',
            'CONFIG_LOG_IN_IRAM',
            'CONFIG_LIBC_MISC_IN_IRAM',
            'CONFIG_ESP_ROM_PRINT_IN_IRAM',
            'CONFIG_ESP_PERIPH_CTRL_FUNC_IN_IRAM',
        ]
        positions = [section.index('| %s |' % symbol) for symbol in symbols]
        self.assertEqual(positions, sorted(positions))
        self.assertIn('13236', section)
        self.assertNotIn('10240', section)

    def test_bt_controller_flash_only_follows_suspend(self) -> None:
        c5 = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            # CONFIG_SPI_FLASH_AUTO_SUSPEND is not set
            # CONFIG_BT_CTRL_RUN_IN_FLASH_ONLY is not set
        '''))))
        section = c5.split('### FLASH SUSPEND\n', 1)[1].split('\n## ', 1)[0]
        self.assertIn('| CONFIG_BT_CTRL_RUN_IN_FLASH_ONLY |', section)
        self.assertIn('实验功能', section)
        c3 = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c3"
            # CONFIG_SPI_FLASH_AUTO_SUSPEND is not set
            # CONFIG_BT_CTRL_RUN_IN_FLASH_ONLY is not set
        '''))))
        self.assertIn('20480', c3.split('### FLASH SUSPEND\n', 1)[1])
        c2 = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c2"
            # CONFIG_BT_CTRL_RUN_IN_FLASH_ONLY is not set
        '''))))
        self.assertIn('1M PHY', c2)
        hidden = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32"
            # CONFIG_BT_CTRL_RUN_IN_FLASH_ONLY is not set
        '''))))
        self.assertNotIn('CONFIG_BT_CTRL_RUN_IN_FLASH_ONLY', hidden)
        psram = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            CONFIG_SPIRAM=y
            # CONFIG_BT_CTRL_RUN_IN_FLASH_ONLY is not set
        '''))))
        self.assertNotIn('CONFIG_BT_CTRL_RUN_IN_FLASH_ONLY', psram)

    def test_bluedroid_host_recommends_nimble(self) -> None:
        bluedroid = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c3"
            CONFIG_BT_ENABLED=y
            CONFIG_BT_BLUEDROID_ENABLED=y
            # CONFIG_BT_NIMBLE_ENABLED is not set
        '''))))
        section = bluedroid.split('### 蓝牙\n', 1)[1].split('\n### ', 1)[0].split('\n## ', 1)[0]
        self.assertIn('| CONFIG_BT_BLUEDROID_ENABLED | Bluedroid | NimBLE |', section)
        self.assertIn('不需要经典蓝牙', section)
        nimble = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c3"
            CONFIG_BT_ENABLED=y
            # CONFIG_BT_BLUEDROID_ENABLED is not set
            CONFIG_BT_NIMBLE_ENABLED=y
        '''))))
        self.assertNotIn('| CONFIG_BT_BLUEDROID_ENABLED |', nimble)
        controller_only = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c3"
            CONFIG_BT_ENABLED=y
            # CONFIG_BT_BLUEDROID_ENABLED is not set
            CONFIG_BT_CONTROLLER_ONLY=y
        '''))))
        self.assertNotIn('| CONFIG_BT_BLUEDROID_ENABLED |', controller_only)

    def test_bluedroid_memory_options_stay_with_that_host(self) -> None:
        bluedroid = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32"
            CONFIG_BT_BLUEDROID_ENABLED=y
            CONFIG_BT_ACL_CONNECTIONS=4
            CONFIG_BTDM_CTRL_BLE_MAX_CONN=3
            CONFIG_BTDM_CTRL_BR_EDR_MAX_ACL_CONN=2
            CONFIG_BT_SMP_MAX_BONDS=15
            # CONFIG_BT_BLE_DYNAMIC_ENV_MEMORY is not set
            CONFIG_SPIRAM=y
            # CONFIG_BT_ALLOCATION_FROM_SPIRAM_FIRST is not set
            # CONFIG_BT_BLUEDROID_TASK_STACK_IN_EXT_MEM is not set
            # CONFIG_BT_BLUEDROID_BTU_TASK_STACK_IN_EXT_MEM is not set
        '''))))
        section = bluedroid.split('### 蓝牙\n', 1)[1].split('\n### ', 1)[0].split('\n## ', 1)[0]
        for symbol in (
            'CONFIG_BT_ACL_CONNECTIONS',
            'CONFIG_BTDM_CTRL_BLE_MAX_CONN',
            'CONFIG_BTDM_CTRL_BR_EDR_MAX_ACL_CONN',
            'CONFIG_BT_SMP_MAX_BONDS',
            'CONFIG_BT_BLE_DYNAMIC_ENV_MEMORY',
            'CONFIG_BT_ALLOCATION_FROM_SPIRAM_FIRST',
            'CONFIG_BT_BLUEDROID_TASK_STACK_IN_EXT_MEM',
        ):
            self.assertIn(symbol, section)
        self.assertIn('2 × 1024', section)
        self.assertIn('1 × 1229', section)
        self.assertNotIn('CONFIG_BT_BLUEDROID_BTU_TASK_STACK_IN_EXT_MEM', section)
        nimble = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32"
            # CONFIG_BT_BLUEDROID_ENABLED is not set
            CONFIG_BT_NIMBLE_ENABLED=y
            CONFIG_BT_ACL_CONNECTIONS=4
            CONFIG_BTDM_CTRL_BLE_MAX_CONN=3
            CONFIG_BT_SMP_MAX_BONDS=15
            # CONFIG_BT_BLE_DYNAMIC_ENV_MEMORY is not set
            CONFIG_SPIRAM=y
            # CONFIG_BT_ALLOCATION_FROM_SPIRAM_FIRST is not set
        '''))))
        for symbol in (
            'CONFIG_BT_ACL_CONNECTIONS',
            'CONFIG_BTDM_CTRL_BLE_MAX_CONN',
            'CONFIG_BT_SMP_MAX_BONDS',
            'CONFIG_BT_BLE_DYNAMIC_ENV_MEMORY',
            'CONFIG_BT_ALLOCATION_FROM_SPIRAM_FIRST',
        ):
            self.assertNotIn('| %s |' % symbol, nimble)
        no_psram = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32"
            CONFIG_BT_BLUEDROID_ENABLED=y
            # CONFIG_SPIRAM is not set
            # CONFIG_BT_ALLOCATION_FROM_SPIRAM_FIRST is not set
            # CONFIG_BT_BLUEDROID_TASK_STACK_IN_EXT_MEM is not set
        '''))))
        self.assertNotIn('CONFIG_BT_ALLOCATION_FROM_SPIRAM_FIRST', no_psram)
        self.assertNotIn('CONFIG_BT_BLUEDROID_TASK_STACK_IN_EXT_MEM', no_psram)

    def test_nimble_and_bleprph_savings(self) -> None:
        text = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c3"
            CONFIG_BT_NIMBLE_SECURITY_ENABLE=y
            CONFIG_BT_NIMBLE_SM_SC=y
            CONFIG_BT_NIMBLE_MAX_CONNECTIONS=3
            CONFIG_BT_NIMBLE_MAX_BONDS=3
            CONFIG_BT_NIMBLE_ENABLE_CONN_REATTEMPT=y
            CONFIG_BT_NIMBLE_TRANSPORT_EVT_COUNT=30
            # CONFIG_BT_NIMBLE_LOW_SPEED_MODE is not set
            CONFIG_BT_NIMBLE_GATT_MAX_PROCS=4
            CONFIG_BT_NIMBLE_MAX_CCCDS=8
            CONFIG_BT_NIMBLE_LL_CFG_FEAT_LE_ENCRYPTION=y
            CONFIG_SPI_FLASH_SUPPORT_GD_CHIP=y
            CONFIG_SPI_FLASH_ENABLE_ENCRYPTED_READ_WRITE=y
            CONFIG_COMPILER_OPTIMIZATION_DEBUG=y
            # CONFIG_COMPILER_OPTIMIZATION_SIZE is not set
            # CONFIG_COMPILER_OPTIMIZATION_ASSERTIONS_DISABLE is not set
            CONFIG_LOG_DEFAULT_LEVEL=3
            CONFIG_LOG_DEFAULT_LEVEL_INFO=y
            # CONFIG_LOG_DEFAULT_LEVEL_NONE is not set
            CONFIG_VFS_SUPPORT_IO=y
            CONFIG_VFS_SUPPORT_TERMIOS=y
            CONFIG_ESP_COEX_SW_COEXIST_ENABLE=y
        '''))))
        section = text.split('### 蓝牙\n', 1)[1].split('\n### ', 1)[0].split('\n## ', 1)[0]
        for symbol in (
            'CONFIG_BT_NIMBLE_SECURITY_ENABLE',
            'CONFIG_BT_NIMBLE_SM_SC',
            'CONFIG_BT_NIMBLE_MAX_CONNECTIONS',
            'CONFIG_BT_NIMBLE_MAX_BONDS',
            'CONFIG_BT_NIMBLE_ENABLE_CONN_REATTEMPT',
            'CONFIG_BT_NIMBLE_TRANSPORT_EVT_COUNT',
            'CONFIG_BT_NIMBLE_LOW_SPEED_MODE',
        ):
            self.assertIn(symbol, section)
        self.assertIn('2048', section)
        self.assertIn('2016', section)
        self.assertIn('480', section)
        self.assertNotIn('CONFIG_BT_NIMBLE_GATT_MAX_PROCS', text)
        self.assertNotIn('CONFIG_BT_NIMBLE_MAX_CCCDS', text)
        self.assertNotIn('CONFIG_BT_NIMBLE_LL_CFG_FEAT_LE_ENCRYPTION', text)
        self.assertNotIn('CONFIG_SPI_FLASH_SUPPORT_GD_CHIP', text)
        self.assertIn('696', text)
        self.assertIn('| CONFIG_COMPILER_OPTIMIZATION_SIZE | DEBUG | SIZE |', text)
        self.assertIn('取决于程序本身', text)
        self.assertNotIn('8912', text)
        self.assertNotIn('| CONFIG_COMPILER_OPTIMIZATION_PERF |', text)
        self.assertIn('8456', text)
        self.assertIn('| CONFIG_LOG_DEFAULT_LEVEL | INFO | WARN |', text)
        self.assertIn('取决于程序里编译进去的日志', text)
        self.assertNotIn('2568', text)
        self.assertNotIn('CONFIG_ESP_COEX_SW_COEXIST_ENABLE', text)
        self.assertIn('3000', text)
        self.assertIn('424', text)
        already_none = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c3"
            CONFIG_LOG_DEFAULT_LEVEL=0
            CONFIG_LOG_DEFAULT_LEVEL_NONE=y
        '''))))
        self.assertNotIn('| CONFIG_LOG_DEFAULT_LEVEL |', already_none)
        perf = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c3"
            CONFIG_COMPILER_OPTIMIZATION_PERF=y
            # CONFIG_COMPILER_OPTIMIZATION_SIZE is not set
        '''))))
        self.assertIn('| CONFIG_COMPILER_OPTIMIZATION_SIZE | PERF | SIZE |', perf)
        sized = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c3"
            CONFIG_COMPILER_OPTIMIZATION_SIZE=y
        '''))))
        self.assertNotIn('| CONFIG_COMPILER_OPTIMIZATION_SIZE |', sized)
        c6 = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c6"
            CONFIG_BT_NIMBLE_MAX_CONNECTIONS=3
        '''))))
        self.assertIn('2 × 1024', c6)
        self.assertIn('2048', c6.split('### 蓝牙\n', 1)[1])

    def test_nano_format_is_preferred_and_picolibc_excludes_newlib(self) -> None:
        sdk = parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            CONFIG_LIBC_NEWLIB=y
            # CONFIG_LIBC_NEWLIB_NANO_FORMAT is not set
            # CONFIG_LIBC_PICOLIBC is not set
        ''')))
        text = render_config(sdk)
        section = text.split('### libc\n', 1)[1].split('\n### ', 1)[0].split('\n## ', 1)[0]
        self.assertLess(section.index('CONFIG_LIBC_NEWLIB_NANO_FORMAT'), section.index('CONFIG_LIBC_PICOLIBC'))
        self.assertIn('512', section)
        self.assertIn('互斥', section)
        self.assertIn('nano', section)
        already = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            # CONFIG_LIBC_NEWLIB is not set
            CONFIG_LIBC_PICOLIBC=y
        '''))))
        self.assertNotIn('CONFIG_LIBC_NEWLIB_NANO_FORMAT', already)
        self.assertNotIn('| CONFIG_LIBC_PICOLIBC |', already)

    def test_task_stacks_list_defaults_as_optional(self) -> None:
        sdk = parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            CONFIG_ESP_MAIN_TASK_STACK_SIZE=3584
            CONFIG_ESP_TIMER_TASK_STACK_SIZE=3584
            CONFIG_FREERTOS_TIMER_TASK_STACK_DEPTH=2048
            CONFIG_ESP_SYSTEM_EVENT_TASK_STACK_SIZE=2304
            CONFIG_LWIP_TCPIP_TASK_STACK_SIZE=3072
            CONFIG_FREERTOS_IDLE_TASK_STACKSIZE=1536
        ''')))
        text = render_config(sdk)
        self.assertIn('### 任务栈', text)
        section = text.split('### 任务栈\n', 1)[1].split('\n### ', 1)[0].split('\n## ', 1)[0]
        for symbol in (
            'CONFIG_ESP_MAIN_TASK_STACK_SIZE',
            'CONFIG_ESP_TIMER_TASK_STACK_SIZE',
            'CONFIG_FREERTOS_TIMER_TASK_STACK_DEPTH',
            'CONFIG_ESP_SYSTEM_EVENT_TASK_STACK_SIZE',
            'CONFIG_LWIP_TCPIP_TASK_STACK_SIZE',
            'CONFIG_FREERTOS_IDLE_TASK_STACKSIZE',
        ):
            self.assertIn(symbol, section)
            self.assertIn('减小', section)
        reduced = render_config(parse_sdkconfig_text(_header('5.5.4', textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            CONFIG_ESP_MAIN_TASK_STACK_SIZE=2048
            CONFIG_FREERTOS_IDLE_TASK_STACKSIZE=1024
        '''))))
        self.assertNotIn('CONFIG_ESP_MAIN_TASK_STACK_SIZE', reduced)
        self.assertNotIn('CONFIG_FREERTOS_IDLE_TASK_STACKSIZE', reduced)

    def test_version_specific_symbols(self) -> None:
        body = textwrap.dedent('''\
            CONFIG_IDF_TARGET="esp32c5"
            # CONFIG_FREERTOS_PLACE_FUNCTIONS_INTO_FLASH is not set
            CONFIG_RINGBUF_IN_IRAM=y
        ''')
        v55 = render_config(parse_sdkconfig_text(_header('5.5.4', body)))
        v61 = render_config(parse_sdkconfig_text(_header('6.1.1', body)))
        self.assertIn('CONFIG_FREERTOS_PLACE_FUNCTIONS_INTO_FLASH', v55)
        self.assertNotIn('CONFIG_RINGBUF_IN_IRAM', v55)
        self.assertIn('CONFIG_RINGBUF_IN_IRAM', v61)
        self.assertNotIn('CONFIG_FREERTOS_PLACE_FUNCTIONS_INTO_FLASH', v61)
        self.assertIn('10312', v55)
        self.assertNotIn('8192', v55)

    def test_since_skips_older_patch(self) -> None:
        rule = _rule(since='5.5.3')
        older = parse_sdkconfig_text(_header('5.5.2', 'CONFIG_SAMPLE=y\nCONFIG_IDF_TARGET="esp32c5"\n'))
        newer = parse_sdkconfig_text(_header('5.5.3', 'CONFIG_SAMPLE=y\nCONFIG_IDF_TARGET="esp32c5"\n'))
        self.assertNotIn('CONFIG_SAMPLE', render_config(older, [rule], [], ['common.yaml']))
        self.assertIn('CONFIG_SAMPLE', render_config(newer, [rule], [], ['common.yaml']))

    def test_requires_and_unless(self) -> None:
        rule = _rule(requires=['CONFIG_NEED'], unless=['CONFIG_BLOCK'])
        blocked = parse_sdkconfig_text('CONFIG_SAMPLE=y\nCONFIG_NEED=y\nCONFIG_BLOCK=y\n')
        missing = parse_sdkconfig_text('CONFIG_SAMPLE=y\n')
        ready = parse_sdkconfig_text('CONFIG_SAMPLE=y\nCONFIG_NEED=y\n# CONFIG_BLOCK is not set\n')
        self.assertNotIn('CONFIG_SAMPLE', render_config(blocked, [rule], [], ['common.yaml']))
        self.assertNotIn('CONFIG_SAMPLE', render_config(missing, [rule], [], ['common.yaml']))
        self.assertIn('CONFIG_SAMPLE', render_config(ready, [rule], [], ['common.yaml']))

    def test_unknown_version_note(self) -> None:
        sdk = parse_sdkconfig_text('CONFIG_IDF_TARGET="esp32c5"\nCONFIG_ESP_WIFI_RX_IRAM_OPT=y\n')
        text = render_config(sdk)
        self.assertIn('未能从 sdkconfig 读出', text)
        self.assertIn('CONFIG_ESP_WIFI_RX_IRAM_OPT', text)
        self.assertNotIn('CONFIG_FREERTOS_PLACE_FUNCTIONS_INTO_FLASH', text)


class KconfigFilterTest(unittest.TestCase):
    def test_missing_symbol_is_dropped(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            component = os.path.join(root, 'components', 'demo')
            os.makedirs(component)
            with open(os.path.join(component, 'Kconfig'), 'w', encoding='utf-8') as handle:
                handle.write('config ESP_WIFI_RX_IRAM_OPT\n    bool\n')
            hidden = os.path.join(root, '.git')
            os.makedirs(hidden)
            with open(os.path.join(hidden, 'Kconfig'), 'w', encoding='utf-8') as handle:
                handle.write('config NOT_IN_TREE\n')
            kept, missing = filter_rules([
                {'id': 'keep', 'symbol': 'CONFIG_ESP_WIFI_RX_IRAM_OPT'},
                {'id': 'drop', 'symbol': 'CONFIG_NOT_IN_TREE'},
            ], root)
        self.assertEqual([item['id'] for item in kept], ['keep'])
        self.assertEqual(missing, ['CONFIG_NOT_IN_TREE'])


class RunTest(unittest.TestCase):
    def test_writes_report_and_notes_revision_mismatch(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            sdk_path = os.path.join(root, 'sdkconfig')
            with open(sdk_path, 'w', encoding='utf-8') as handle:
                handle.write(_header('5.5.4', 'CONFIG_IDF_TARGET="esp32c5"\nCONFIG_ESP_WIFI_RX_IRAM_OPT=y\n'))
            build = os.path.join(root, 'build')
            os.makedirs(build)
            with open(os.path.join(build, 'project_description.json'), 'w', encoding='utf-8') as handle:
                json.dump({'git_revision': 'v6.1.1', 'config_file': sdk_path}, handle)
            path = run(root, build, check_kconfig=False)
            with open(path, encoding='utf-8') as handle:
                text = handle.read()
        self.assertTrue(path.endswith('mem-optimize-config.md'))
        self.assertIn('5.5.4', text)
        self.assertIn('v6.1.1', text)
        self.assertIn('sdkconfig', text)
        self.assertIn('CONFIG_ESP_WIFI_RX_IRAM_OPT', text)

    def test_sdkconfig_file_writes_report_beside_it(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            sdk_path = os.path.join(root, 'customer-sdkconfig')
            with open(sdk_path, 'w', encoding='utf-8') as handle:
                handle.write(_header('6.1.1', 'CONFIG_IDF_TARGET="esp32c5"\nCONFIG_ESP_WIFI_RX_IRAM_OPT=y\n'))
            path = run(sdk_path, check_kconfig=False)
            with open(path, encoding='utf-8') as handle:
                text = handle.read()
        self.assertEqual(os.path.dirname(path), root)
        self.assertTrue(path.endswith('mem-optimize-config.md'))
        self.assertIn('6.1.1', text)
        self.assertIn('系列 6.x', text)
        self.assertIn('CONFIG_ESP_WIFI_RX_IRAM_OPT', text)


if __name__ == '__main__':
    unittest.main()
