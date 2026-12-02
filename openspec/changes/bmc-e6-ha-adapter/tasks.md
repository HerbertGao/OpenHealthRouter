# Tasks

## 1. 适配器与映射路由

- [x] 1.1 `mapping.py` 增加可选 `adapter` 选择器（默认 `entity-mapper`）与适配器常量；旧映射不变
- [x] 1.2 新增 `bmc_e6_ha.py`：`BmcE6HaConverter` 实现 `IngestConverter`，委托 `map_state_to_event`
- [x] 1.3 适配器固定读取 `record_no` / `record_date` / `source`，`source.integration` 与通道无关
- [x] 1.4 `ingestion.state_converter` 按映射选择适配器，接入现有状态变化路径
- [x] 1.5 `config_flow.py` 与 `strings.json` 增加适配器选择器；选中 bmc 时自动写入属性名

## 2. 身份、时间与跳过规则

- [x] 2.1 `record_no` → `source.nativeId`；通道写入 `context.channel` 与 `evidence.rawAttributes`，不进身份字段
- [x] 2.2 `record_date` 归一为纯日期，事件恒为 `precision: day`；`T12:00:00` 编码只取日期
- [x] 2.3 缺 `record_no` → `native_id_missing`，不退回内容散列；缺 `record_date` → `time_unavailable`，不可解析 → `time_not_parseable`，都不回退 `last_changed`
- [x] 2.4 无治疗时长的空占位记录 → `record_empty`（时长为 0，或属性 `treatTime` / `treat_time_h` 为 0）；真实 0 AHI 等仍入库；两个新原因码加入 `CONVERSION_REASONS` 闭集
- [x] 2.5 `provenance.converter` 标记为 `bmc-e6-ha-adapter@1`，与通用 `entity-mapper` 区分

## 3. 测试与向量

- [x] 3.1 单元测试：通道不改变身份、不同设备不合并、日期精度、评分派生标记、跳过规则
- [x] 3.2 端到端测试：ble / cloud / mini_ble 只入库一条；两台设备各自保留；评分不覆盖观察；空记录与缺 `record_no` 被跳过
- [x] 3.3 合成黄金向量：`bmc-record-no-channel-ble`、`bmc-record-no-channel-cloud`（同一 `expected_id`）、`bmc-record-no-device-b`、`bmc-therapy-score-derived`
- [x] 3.4 `examples/synthetic_bmc_e6_ha_converter.py` 演示三通道同一 `eventId`
- [x] 3.5 第 4 期体脂秤向量与测试全部保持通过（含 `scale-native-id-channel-a/b`）

## 4. 文档与状态

- [x] 4.1 更新 `docs/entity-mapping.md` 的 bmc-e6-ha 章节：适配器选择器、属性契约、跳过规则与身份
- [x] 4.2 更新 `docs/integration-sdk.md`：第二个适配器、原因码与 `adapter` 字段
- [x] 4.3 更新 `docs/health-event.md`：通道写入非身份字段
- [x] 4.4 更新 `docs/device-acceptance.md`：只加合成约定，真机项仍不勾选
- [x] 4.5 更新 `docs/roadmap.md` 第 5 期实现状态：适配器与合成测试落地，真机字段校对未开始，本期不标记完成

## 5. 未完成（后续变更）

- [ ] 5.1 真机字段校对：在真实 bmc-e6-ha 环境中确认属性名、`record_date` 编码与空记录形态
- [ ] 5.2 真实设备验收结论按 `docs/device-acceptance.md` 在本机记录，脱敏后转成合成回归向量
- [ ] 5.3 确认后再决定是否把第 5 期在 `docs/roadmap.md` 标记完成
