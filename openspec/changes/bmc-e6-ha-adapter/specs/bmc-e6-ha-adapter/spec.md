# Spec Delta

## ADDED Requirements

### Requirement: bmc-e6-ha 映射通过适配器选择器路由

映射 MAY 声明 `adapter` 选择器（`entity-mapper` 或 `bmc-e6-ha`，默认 `entity-mapper`）。声明为 `bmc-e6-ha` 的映射 MUST 由 bmc-e6-ha 适配器处理；未声明或声明为 `entity-mapper` 的映射 MUST 保持既有通用路径行为不变。适配器 MUST 只读映射配置的源实体，MUST NOT 依赖写死的现场实体 ID。

#### Scenario: 旧映射行为不变

- **WHEN** 既有映射未声明 `adapter`
- **THEN** 状态变化仍由通用 `entity-mapper` 路径处理，事件字段与之前一致

#### Scenario: bmc 映射走适配器

- **WHEN** 映射声明 `adapter: bmc-e6-ha` 且源实体带有 `record_no`、`record_date`、`source` 属性
- **THEN** 事件由适配器生成，`provenance.converter` 标记为 bmc-e6-ha 适配器版本，可与通用 `entity-mapper` 区分

### Requirement: 原生记录号跨通道去重

bmc-e6-ha 适配器 MUST 把属性 `record_no` 写入 `source.nativeId`，MUST 把 `source.integration` 固定为与通道无关的同一值，通道（`ble` / `cloud` / `mini_ble`）MUST 只写入非身份字段（`context` 或 `evidence.rawAttributes`）。同一设备、同一 `record_no`、同一指标经不同通道到达时 MUST 得到同一个 `eventId`，store MUST 记为重复而非新建。不同设备（`deviceRef` 不同）的相同 `record_no` MUST NOT 合并。

#### Scenario: 三通道到达只有一条事件

- **WHEN** 同一设备同一 `record_no` 的同一指标先后经 `ble`、`cloud`、`mini_ble` 到达（值或到达时间略有差异）
- **THEN** 本地库只有一条事件，`eventId` 三次相同，新建计数只增长一次，重复计数增长两次

#### Scenario: 不同设备的相同 record_no 各自保留

- **WHEN** 两个不同 `deviceRef` 的设备上报相同 `record_no` 与相同指标
- **THEN** 两个事件 `eventId` 不同，本地库两条都保留

#### Scenario: 缺原生记录号必须跳过

- **WHEN** 非评分指标的源实体缺少 `record_no`（缺失或空白）
- **THEN** 该次变化被跳过，原因码为 `native_id_missing`，MUST NOT 退回内容散列生成 `eventId`

### Requirement: 评分按报告日键去重

bmc-e6-ha 的云端评分实体不带 `record_no`。适配器 MUST 仅对 `sleep.therapy_score` 按以下顺序取原生 ID：① 有效 `record_no`；② 属性 `report_key`，但仅当它是 `day:` 前缀加合法 ISO 日期（如 `day:2026-11-11`）时使用；空白、非字符串、`card` 等固定值、`day:` 后日期非法 MUST 被忽略；③ 自拼 `day:{record_date 的日期部分}`。③ MUST 与 ② 同形，使上游补上 `report_key` 后同一天评分的 `eventId` 不变。`report_key` 与 `record_date` 日期不一致时 MUST 以 `report_key` 作为身份且 MUST NOT 静默纠正。上游可能新增的 `report_id` MUST NOT 被读取或进入身份（跨升级不稳定）。非评分指标 MUST NOT 读取 `report_key`，缺 `record_no` 时仍为 `native_id_missing`。

#### Scenario: 评分按报告日去重

- **WHEN** 同一设备同一天的评分重复上报，值不同（如 90 与 95）
- **THEN** 本地库只有一条事件，两次 `eventId` 相同，重复计数增加

#### Scenario: 同日不同通道或不同报告键来源仍是同一条

- **WHEN** 同一天评分分别以 `source=day` 与 `source=card` 到达，或一次带合法 `report_key`、一次由 `record_date` 自拼
- **THEN** 两次 `eventId` 相同，`context.channel` 分别记录实际通道值

#### Scenario: 非日键形式的值被忽略

- **WHEN** `report_key` 为 `card`、空白、非字符串或 `day:` 后日期非法，且存在 `record_date`
- **THEN** 忽略 `report_key`，用自拼的 `day:{record_date}` 作原生 ID

#### Scenario: `card` 回退值也不能替代报告日

- **WHEN** `report_key` 为 `card`（或其它被忽略的值）且没有 `record_date`
- **THEN** 该次变化被跳过，原因码为 `time_unavailable`

#### Scenario: 不同报告日是不同事件

- **WHEN** 评分分别属于两个不同的 `record_date`
- **THEN** 两条事件的 `eventId` 不同，都保留

#### Scenario: 评分缺报告日必须跳过

- **WHEN** 评分既无有效 `record_no`、无可用 `report_key`，也无 `record_date`（含 unavailable 形状，或只有 `report_key` 但无 `record_date`）
- **THEN** 该次变化被跳过，原因码为 `time_unavailable`；`report_key` MUST NOT 替代观察日

#### Scenario: 有原生记录号时优先使用

- **WHEN** 评分实体同时带有 `record_no` 与 `report_key`
- **THEN** `source.nativeId` 取 `record_no`

### Requirement: 报告日保持日期精度

bmc-e6-ha 适配器 MUST 把 `record_date` 作为观察日写入 `observedAt`，事件 MUST 为 `precision: day` 且 `start` 为纯日期。属性值即使携带 `T12:00:00` 之类编码，MUST 只取日期部分，MUST NOT 生成虚构时刻。属性缺失时 MUST 跳过（`time_unavailable`），MUST NOT 回退 `last_changed` 或映射的时间回退开关；不可解析时原因码为 `time_not_parseable`。

#### Scenario: 只有日期时保持 day 精度

- **WHEN** 源实体只提供 `record_date: "2026-11-11"`
- **THEN** 事件 `observedAt.precision` 为 `day`，`start` 为 `2026-11-11`，ISO 日期未被补成时刻

#### Scenario: 缺报告日不补时间

- **WHEN** 源实体缺少 `record_date`，即使映射声明了时间回退开关
- **THEN** 该次变化被跳过，原因码为 `time_unavailable`，本地库不新增行

### Requirement: 空占位记录不写入

bmc-e6-ha 会产出日期边界或次日占位记录，没有有效治疗数据。适配器 MUST 按“无治疗时长”跳过这类记录（属性中的 `treatTime` / `treat_time_h` / `runTime` 为 0，或本条指标是治疗时长且值为 0），原因码为 `record_empty`，MUST NOT 把它当作真实读数写入。三个时长信号按此优先级取第一个有效值。AHI、漏气率、评分等为 0 仍可能是有效读数，MUST 入库。

#### Scenario: 空记录被跳过

- **WHEN** 治疗时长上报值为 0，或实体属性中的 `treatTime` / `treat_time_h` / `runTime` 为 0
- **THEN** 本地库不新增行，接入状态记录原因码 `record_empty`

#### Scenario: 真实的 0 AHI 夜晚入库

- **WHEN** AHI 上报值为 0，且没有治疗时长为 0 的信号
- **THEN** 事件被写入，值为 0，`precision` 为 `day`

#### Scenario: 占位编码的日期不制造事件

- **WHEN** 占位记录的 `record_date` 形如 `2026-11-11T12:00:00`
- **THEN** 只按 2026-11-11 判断日期，不生成带时刻的事件

### Requirement: 厂商评分与设备观察分离

云端评分 MUST 映射为 `derived.vendor` 并携带 `estimated`；设备观察（AHI、治疗时长、漏气率）MUST 保持 `observation`。评分为独立指标与独立 `eventId`，写入评分 MUST NOT 改写或删除任何观察事件。

#### Scenario: 评分是派生事件

- **WHEN** 评分映射声明 `derived.vendor` 与 `estimated`
- **THEN** 评分事件的 `provenance.type` 为 `derived.vendor` 且质量标记含 `estimated`

#### Scenario: 同记录观察仍是观察

- **WHEN** 同一 `record_no` 的 AHI、治疗时长、漏气率与评分同时入库
- **THEN** 观察事件的 `provenance.type` 为 `observation`，评分写入后观察事件仍存在且未被修改

### Requirement: 不重写采集逻辑，也不扩大采集侧上限

本仓 MUST NOT 重写 bmc-e6-ha 的采集、通道切换或存储逻辑，只做接收与映射。bmc-e6-ha 的约 730 条热数据上限 MUST NOT 被当作 OpenHealthRouter 健康库的上限；本仓按事件追加，不做环形覆盖。MUST NOT 抽象通用 Connector SDK，MUST NOT 为第三、第四种设备预留框架。

#### Scenario: 采集侧上限不传导

- **WHEN** 同一设备累计入库的事件数超过 730 条
- **THEN** 本仓不因该上限删除或覆盖既有事件

#### Scenario: 本期不引入通用框架

- **WHEN** 审查本期改动
- **THEN** 只存在 bmc-e6-ha 一个专用适配器实现，没有通用连接器框架或第三种设备预留
