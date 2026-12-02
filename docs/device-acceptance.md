# 设备验收清单（待维护者本地确认）

对应 `openspec/changes/health-export/tasks.md` 7.1。真实体脂秤无法由自动化测试替代，本清单由维护者在自己的 Home Assistant 环境逐项确认。

**记录规则**：只在本机记录“通过 / 不通过 / 备注”。仓库、issue、PR 和本文档不得写入真实体重、体脂率、BMI、设备序列号、账号、截图或可识别个人的 subjectRef。需要举例时使用 `tests/fixtures/synthetic/` 的合成值。

## 1. 体重语义

- [ ] 一次称重只产生一条 `body.weight` 事件，单位为规范 `kg`。
- [ ] `observedAt` 来自设备提供的测量时间，而不是映射保存时间。
- [ ] 若来源只有 HA `last_changed`，事件带有 `observed_time_from_ha_state`，且没有被当作精确测量时间。
- [ ] 同一原生记录重复到达（属性刷新、集成重载）不新增事件；`eventId` 保持稳定。
- [ ] 体重数值与设备显示值一致（差异只允许来自明确声明的单位换算，并带 `unit_converted`）。

## 2. 体脂率与 BMI

- [ ] 体脂率保存为 `body.fat_percentage`，单位 `%`。
- [ ] 体脂率标记为 `derived.vendor` 并带 `estimated`，没有被记录成原始观察。
- [ ] BMI 使用注册单位 `kg/m²`；由 HA 实体直接读取时，来源与派生性质与映射配置一致。
- [ ] 设备只给体重、映射自行推算 BMI 时，事件标记为 `derived.openhealthrouter`，不冒充设备测量。
- [ ] 厂商原始值没有被“看起来更精确”的重算覆盖。

## 3. 测量者归属

- [ ] 映射引用的是已登记的本地 `subjectRef`，不是姓名或手机号。
- [ ] 共享体脂秤无法确认站立者时，不会静默归到最近使用者；必要时保留 `subject_unconfirmed` 或等待用户确认。
- [ ] 删除仍被映射引用的测量者时，Options Flow 拒绝操作。

## 4. 时间与质量

- [ ] 纯日期来源保持 `precision: day`，没有被补成中午或当前时刻。
- [ ] 时区来自 HA 配置，跨时区日期级事件不会被固定偏移推算。
- [ ] 质量问题只使用注册表内的代码。

## 5. 导出与隐私

- [ ] 默认导出不包含设备引用、测量者、测量上下文和原始属性。
- [ ] 需要识别对象时必须显式打开开关，预览显示实际生效的层级。
- [ ] 零事件时确认投递不发请求，并记录 `skipped_no_events`。
- [ ] Webhook 失败后本地事件仍保留，可以显式重试。
- [ ] 日志、投递审计和服务响应中没有健康值、URL 或密钥。

## 6. bmc-e6-ha 睡眠治疗（合成约定 + 首轮真机形状校对）

本节对应 `openspec/changes/bmc-e6-ha-adapter/`。适配器与端到端测试只用合成实体（`sensor.synthetic_bmc_e6_*`）与合成数值。首轮真机校对已完成形状层面的确认（见下方备注）；数值与设备标识仍按本文开头的规定只留在本机，不写入仓库。

### 已由合成测试覆盖的约定

- 同一设备、同一 `record_no`、同一指标经 `ble` / `cloud` / `mini_ble` 到达只入库一条，`eventId` 相同。
- 两个不同 `deviceRef` 的相同 `record_no` 各自保留。
- 只有 `record_date` 时保持 `precision: day`；`T12:00:00` 编码只取日期。
- 云端评分固定按报告日去重：原生 ID 只取合法 `report_key`（只能是 `day:` + ISO 日期；`card` 等固定值忽略）或自拼 `day:{record_date}`；`record_no` 只进证据、不进 `source.nativeId`。同一天经 `day` / `card` 到达只入库一条，不同日各一条；历史形态（仅 `record_date`）与现网形态（同时有 `record_no` + `report_key`）同日 `eventId` 相同。`report_id` 暂不使用。
- 云端评分是 `derived.vendor` + `estimated`，AHI / 时长 / 漏气率仍是 `observation`，评分不覆盖观察。
- 缺 `record_no`（仅非评分）、缺 `record_date`、无治疗时长的空占位记录被跳过，原因码分别是 `native_id_missing`、`time_unavailable`、`record_empty`。真实的 0 AHI 夜晚仍入库。
- `runTime` 为 0 与 `treatTime` / `treat_time_h` 为 0 同样按空记录处理。

### 真机项

- [ ] 确认 bmc-e6-ha 实际属性名是 `record_no`、`record_date`、`source`，并确认 `source` 的取值集合。
  - 备注（第二次真机复核，只写形状）：治疗实体 `record_no` / `record_date` / `source` 仍一致（`source` 为 `ble`，`cloud` / `mini_ble` 仍未观察到）；评分实体已同时出现 `record_no` 与 `report_key=day:YYYY-MM-DD`，`source` 为 `day`（`card` 与 `source=card` 仍未观察到）。评分身份在 OHR 侧已固定走日键，`record_no` 仅作证据。
- [ ] 确认空记录的真实形态（是否为 0 值、`record_date` 是否带 `T12:00:00`），必要时调整 `record_empty` 判定。（未观察到）
- [ ] 确认同一晚数据经 BLE 与云端先后到达时，`eventId` 稳定、库内只有一条。（未观察到）
- [ ] 确认多台设备同号 `recordNo` 需要分别配置 `deviceRef`，并明确不填时的后果。（未观察到；家里目前只有一台设备，多设备无法在真机验证，合成测试已覆盖须按台配置 `deviceRef`）
- [ ] 确认 730 条热数据上限只影响 bmc-e6-ha 采集侧，不影响本仓已入库事件。（未观察到）
- [ ] 真机结论只在本机记录，脱敏后再补成合成回归向量。

## 7. 确认结论

在本机填写，不提交仓库：

| 项目 | 结果 | 备注（不含数值与设备标识） |
| --- | --- | --- |
| 体重语义 | 待确认 | |
| 体脂率 / BMI 派生标记 | 待确认 | |
| 测量者归属 | 待确认 | |
| 时间与日期精度 | 待确认 | |
| 导出默认面与失败语义 | 待确认 | |
| bmc-e6-ha 字段与去重（合成已过，真机待确认） | 待确认 | |

全部通过后，由维护者更新 OpenSpec tasks 7.1，并把确认过的形状补成合成回归向量。当前仓库中的向量仍是未确认的合成样例。
