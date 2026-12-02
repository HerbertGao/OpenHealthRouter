# Design

## Context

参见 proposal.md - Why。现状约束（已核对本仓代码）：`converters.py` 已有 `IngestConverter` 协议与 `HaEntityConverter`；`mapping.py` 的 `map_state_to_event` 已经支持 `native_id_attribute`、`observed_at_attribute`、日汇总不回退 `last_changed`、以及 `precision: day`；`identity.py` 的模式 A 身份为 `subjectRef + metric + sourceIntegration + sourceNativeId + deviceRef`，不含通道、值、时间；`ingestion.py` 目前固定使用 `HaEntityConverter`；`config_flow.py` 用 `EntityMapping` 字段渲染表单，`extra="forbid"` 且新增可选字段对旧数据兼容。

## Goals / Non-Goals

**Goals:**

- 用合成数据证明：同一设备同一 `recordNo` 的同一指标经 ble / cloud / mini_ble 到达只入库一条；不同设备的相同 `recordNo` 不合并。
- 只有报告日时保持 `precision: day`，不补虚构时刻，也不回退 `last_changed`。
- 云端评分是 `derived.vendor` + `estimated`，设备观察保持 `observation`，评分不覆盖观察。
- 适配器可被测试直接调用，行为可文档化；实体选择完全由映射配置决定。
- 第 4 期体脂秤路径与向量全部保持通过。

**Non-Goals:**

- 不重写 bmc-e6-ha 采集逻辑，不连真实设备，不做真机字段校对。
- 不抽象通用 Connector SDK，不为第三、第四种设备预留框架。
- 不新增数据库迁移，不改 `schemaVersion`，不改事件身份字段集。
- 不把 bmc-e6-ha 的约 730 条热数据上限当作本仓健康库上限。

## Decisions

### D1: 适配器是 `map_state_to_event` 之上的薄专用层，不是新框架

`BmcE6HaConverter` 实现 `IngestConverter`，`kind` 仍是 `ha_entity`（输入确实是 HA 实体）。它先把 bmc-e6-ha 的属性契约套到映射与状态视图上，再委托 `map_state_to_event`，最后补 `context` / `evidence` / `provenance.converter` 并重新校验一次（这些字段都不参与身份，`eventId` 不变）。

映射新增可选 `adapter: Literal["entity-mapper", "bmc-e6-ha"]`（默认 `entity-mapper`）。`ingestion.state_converter` 按该字段选择实现，旧映射行为不变。

- 备选：按 HA 平台名自动识别 bmc 实体 → 拒绝：需要假定外部集成的 domain，且会让既有映射行为静默变化。
- 备选：另建一套 bmc 专用映射配置 → 拒绝：等于第二套词汇与第二份校验。

### D2: 身份沿用模式 A，通道绝不进身份

`source.integration` 固定为 `bmc-e6-ha`（构造参数可覆盖，测试用 `synthetic_bmc_e6_ha`），`source.nativeId` = `record_no`，`deviceRef` 来自映射。通道 `ble` / `cloud` / `mini_ble` 只写入 `context.channel` 与 `evidence.rawAttributes.source`。

因此同一设备、同一记录、同一指标不论从哪条通道、带什么值、什么时刻到达，`eventId` 都相同，store 记为重复。不同设备靠 `deviceRef` 区分，相同 `recordNo` 不会合并。

代价：`deviceRef` 必须按设备填写；两台设备都不填时，同一 `recordNo` 会被当成同一条。这一点写进文档，不在本期加新的必填校验。

### D3: 报告日只取日期，缺日期就跳过

`record_date` 归一为纯日期（`T12:00:00` 之类的编码只保留日期部分），事件因此恒为 `precision: day`。属性缺失 → `time_unavailable`；有值但不可解析 → `time_not_parseable`。适配器把映射的 `fallback_time` 强制置空，任何情况下都不回退 `last_changed`。

- 备选：把 `record_date` 上的时刻原样传递 → 拒绝：那会把占位编码变成"真实测量时刻"，与 spec 的日期级语义冲突。

### D4: 三种跳过互不掩盖，缺原生 ID 不退回内容散列

先看 `record_no`：缺失即 `native_id_missing`（评分例外，见 D7）。再看 `record_date`。最后跑映射（值/单位/时间）。空占位记录按无治疗时长判断：属性中的 `treatTime` / `treat_time_h` / `runTime` 为 0，或本条就是治疗时长且值为 0，判为 `record_empty`。AHI、漏气率、评分等为 0 仍可能是有效读数，不得一律跳过。

缺原生 ID 时**必须**跳过：模式 B 的内容散列会把同一记录的不同通道算成不同事件，正是本期要排除的重复计数。两个新原因码加入 `converters.CONVERSION_REASONS` 闭集。

代价：没有治疗时长信号时，只能靠治疗时长指标本身是否为 0 来识别空记录；AHI 实体若在采集侧尚未过滤、又没有带上 `treatTime`，偶发的全零占位记录仍可能被当成 0 AHI 入库。真机字段校对时再确认属性是否稳定带有时长信号。

### D5: 厂商评分与设备观察分开建模

评分与 AHI / 时长 / 漏气是不同指标、不同 `provenance.type`：评分映射声明 `derived.vendor` + `estimated`，其余保持 `observation`。身份含 `metric`，所以评分是独立事件，写入评分不会改写或删除观察事件（store 只按 `eventId` 插入，不更新其它行）。

### D6: 实体选择靠配置，不猜 ID

适配器只读映射里配置的 `source_entity`，不写死任何来源实体 ID。属性名 `record_no` / `record_date` / `source` 是 bmc-e6-ha 自己的契约，属于来源事实，不是实体 ID，因此在适配器内固定；表单选中该适配器时会自动写入 `native_id_attribute=record_no`、`observed_at_attribute=record_date`，让保存校验与运行时语义一致。

bmc-e6-ha 的约 730 条热数据上限是采集侧缓冲，不是本仓库容量：本仓只按事件追加，不做环形覆盖。

### D7: 评分缺 `record_no` 时用报告日键（真机校对后补）

首轮真机校对发现云端评分实体只有 `record_date`、`score_title`、`score_summary` 与 `source`（取值 `day`，回退 `card`），没有任何记录号，所以按 D4 一律 `native_id_missing`，评分永远入不了库。决策：只对 `sleep.therapy_score` 把原生 ID 改成报告日键，取值顺序为 `record_no` → 合法 `report_key` → 自拼 `day:{record_date}`。`report_key` 只接受 `day:` + 合法 ISO 日期（用 `date.fromisoformat` 校验并归一为 `day:YYYY-MM-DD`）；`card`、空白、非字符串、非法日期一律忽略，退回自拼值。自拼值与 `report_key` 同形，这样上游 bmc-e6-ha 补上 `report_key`（尚未合并）后，同一天评分的 `eventId` 不变；适配器已向前兼容。

- 备选：借用 BLE 的 `record_no` → 拒绝：评分是独立指标与独立记录，借号会把评分错绑到另一个记录上。
- 备选：退回内容散列 → 拒绝：`score_title` / `score_summary` 随文案或通道变化，同一天会分裂成多条，且违反 D4 的排除目标。
- 备选：改用 `report_id` → 拒绝：上游可能新增该属性，但它是按记录而非按日，跨升级不稳定；不读即不进身份。
- 备选：把 `card` 当 `report_key` 直接用 → 拒绝：那是通道兜底固定值，同一天的所有兜底上报共用一个键，和日键格式不一致。
- `report_key` 与 `record_date` 日期不一致时以 `report_key` 为身份且不静默纠正：纠正等于用两个来源猜一个日期，可观测性更差；观察日仍取 `record_date`，无日期则 `time_unavailable`（`report_key` 不是时间来源）。
- 日键派生时 `evidence.rawAttributes` 只放真实存在的 `record_date`、`source` 与（若采用）`report_key`，不伪造 `record_no`。
