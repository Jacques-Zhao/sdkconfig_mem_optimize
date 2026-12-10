# sdkconfig 内存优化

`mem-optimize.py` 读取 ESP-IDF 工程的 `sdkconfig`，列出可以减少内存的配置项。不连接开发板，不编译，也不改配置。

规则按 IDF 的主版本选择：`5.x` 共用一套（`5.x.yaml`），`6.x` 用另一套（`6.x.yaml`）。芯片不在规则适用范围内，或 `sdkconfig` 里没有这个配置项，自动跳过。

## 用法

需要 Python 3 和 PyYAML。

```bash
python /path/to/mem-optimize.py /path/to/project
python /path/to/mem-optimize.py /path/to/sdkconfig
```

不写路径时，使用当前目录。传工程目录时，报告写到 `<project>/build/mem-optimize-config.md`。传 sdkconfig 文件时，报告写到该文件所在目录的 `mem-optimize-config.md`。分析只读这份 sdkconfig，不需要工程里的其他文件。

| 参数 | 作用 |
| --- | --- |
| `-B`、`--build-dir` | 构建目录，默认 `<project>/build` |
| `--idf` | 用来核对规则符号是否还在的 IDF 目录。不写时用环境变量 `IDF_PATH` |
| `--no-kconfig-check` | 不扫描 IDF 源码里的 Kconfig |

`IDF_PATH` 的 `version.txt` 与 `sdkconfig` 同属一个系列时，才会用这份源码核对符号。对不上的规则会跳过，并在报告开头说明。系列不一致时不核对。

## 报告

输出是 Markdown。

```markdown
# 内存配置优化

- IDF：5.5.2（系列 5.x）
- 芯片：esp32c5
- 规则：common.yaml + 5.x.yaml

## 推荐优化

| 配置项 | 当前值 | 建议 | 大约可省 | 内存类型 | 影响 |
| --- | --- | --- | --- | --- | --- |

## 按需优化

### Wi-Fi

| 配置项 | 当前值 | 建议 | 大约可省 | 内存类型 | 影响 |
| --- | --- | --- | --- | --- | --- |

### lwIP

...

## 谨慎优化

| 配置项 | 当前值 | 建议 | 大约可省 | 内存类型 | 影响 |
| --- | --- | --- | --- | --- | --- |
```

三段按优先级排列：

- **推荐优化**：一张表。IRAM 里大部分在这里。
- **按需优化**：按模块分表，模块标题是三级标题，例如 `### Wi-Fi`、`### lwIP`、`### mbedTLS`、`### FLASH SUSPEND`、`### 蓝牙`、`### 任务栈`。FLASH SUSPEND 整节只在 RISC-V 且未打开 PSRAM 时出现。`CONFIG_SPI_FLASH_AUTO_SUSPEND` 说明表中其后各项都要先打开它，并与 `CONFIG_SPI_FLASH_ROM_IMPL` 冲突。`CONFIG_BT_CTRL_RUN_IN_FLASH_ONLY` 也在这一节。任务栈不写目标深度，先看高水位再减小。未打开 `CONFIG_LIBC_NEWLIB_NANO_FORMAT` 时，libc 表优先建议打开它；也可以改用 `CONFIG_LIBC_PICOLIBC`，它与 Newlib 互斥。NimBLE 的数字来自 bleprph 示例 README 的实测，或 Kconfig 写明的每条连接占用。
- **谨慎优化**：一张表。改完可能让异常更难分析，或影响启动。例如 `CONFIG_HAL_ASSERTION_DISABLE`。

每一行是一条命中的配置。有数字的行排在该表前面，按大约可省从大到小。没有数字的写「—」。IRAM、堆、栈的数字不能加在一起。没有命中时，报告写「没有命中可优化的配置项。」
