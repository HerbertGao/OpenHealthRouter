# Proposal

## Why

前四期只有体脂秤一条接入路径，无法证明事件契约、去重与时间模型不是"为体脂秤定制"的。第 5 期用 bmc-e6-ha（瑞迈特/BMC 呼吸机）作为第二个结构不同的来源：它按报告日聚合、带原生记录号 `recordNo`、同一记录会经 BLE、云端与 mini-agent 三条通道重复到达、云端还额外给出厂商评分。这些差异正好压测 `recordNo` 去重、日期级观察与设备观察/厂商派生分离。

本期只做接收与映射：bmc-e6-ha 的采集逻辑不重写，OpenHealthRouter 不连真实设备，全部验收用合成数据。真机字段校对留到后续变更，本期**不**标记完成。

## What Changes

- 新增 bmc-e6-ha 适配器（`IngestConverter` 的第二个具体实现）：在既有 `map_state_to_event` 之上读 bmc-e6-ha 已经写好的实体属性。
- 实体映射新增可选 `adapter` 选择器（默认 `entity-mapper`，兼容既有映射），把 bmc 映射路由到该适配器。
- `record_no` → `source.nativeId`；`source.integration` 固定为 `bmc-e6-ha`，通道 `ble` / `cloud` / `mini_ble` 只进 `context.channel` 与 `evidence.rawAttributes`。
- `record_date` → 观察日，`precision: day`；日期被编码成 `T12:00:00` 时也只看日期。
- 跳过规则：缺 `record_no`、缺 `record_date`、无治疗时长的空占位记录，各自有明确原因码；不退回内容散列、不补虚构时刻。AHI 等为 0 的有效读数仍入库。
- 新增合成黄金向量、适配器单元测试、端到端入站测试与合成示例脚本。
- 更新实体映射、集成 SDK、健康事件、设备验收与路线图文档。

## Capabilities

### New Capabilities

- `bmc-e6-ha-adapter`: 把 bmc-e6-ha 的实体属性转换为按报告日的睡眠治疗事件，并按原生记录号跨通道去重、把厂商评分与设备观察分开。

### Modified Capabilities

（无——`health-event` 契约、`health-event-store` 读写与 `ha-entity-ingestion` 既有行为不变；映射新增的可选 `adapter` 字段是兼容扩展，默认值保持原路径。）

## Impact

- 新增代码：`custom_components/openhealthrouter/bmc_e6_ha.py`（适配器）。
- 修改：`mapping.py`（可选 `adapter` 字段与适配器常量）、`converters.py`（适配器标识与两个跳过原因码）、`ingestion.py`（按映射选择适配器）、`config_flow.py`、`strings.json`（选择器）。
- 测试与样例：`tests/unit/test_bmc_e6_ha.py`、`tests/integration/test_bmc_e6_ha.py`、`tests/fixtures/synthetic/vectors/bmc-*.json`、`examples/synthetic_bmc_e6_ha_converter.py`。
- 数据库：无迁移，`user_version` 不变。
- 依赖：不新增第三方依赖。
- 破坏性：无（旧映射未声明 `adapter` 时行为与之前完全一致）。
- 明确不做：通用 Connector SDK、真机验收、Home Assistant 真实实体接入、第三/第四种设备预留、版本号与 roadmap 完成标记。
