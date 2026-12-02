# Home Assistant 实体映射

实体映射决定“一个 HA 状态如何成为一个健康事件”。这是首版最核心的配置，也是最容易产生错误健康语义的位置。

## 1. 映射原则

- 只处理用户明确选择的实体，不自动把名称含 `weight`、`sleep` 的实体全部接入。
- 一个映射只产生一种逻辑指标；血压等多组件测量使用专门的组件映射。
- 来源集成负责设备协议，OpenHealthRouter 不修改源实体或设备配置。
- 映射配置声明事实和转换规则，不让大模型猜测字段。
- 无法确定测量者、时间或数据性质时，保留不确定性并添加质量问题。

## 2. 逻辑配置

以下 JSON 只用于解释字段，不表示首版支持 YAML 或要求用户手写 JSON；实际配置通过 Config Flow / Options Flow 完成。

```json
{
  "mappingId": "scale_weight",
  "enabled": true,
  "sourceEntity": "sensor.scale_weight",
  "subjectRef": "subject_local_1",
  "deviceRef": "device_local_1",
  "metric": "body.weight",
  "valueFrom": "state",
  "unit": "kg",
  "nativeIdFrom": "attributes.measurement_id",
  "observedAtFrom": "attributes.measured_at",
  "fallbackTime": "state.last_changed",
  "timePrecision": "second",
  "provenanceType": "observation",
  "qualityIssues": []
}
```

| 配置 | 要求 |
| --- | --- |
| `sourceEntity` | 必须存在且不能属于 OpenHealthRouter 自身 |
| `subjectRef` | 指向已登记的本地测量者；只能用内部 ID，不能用姓名、手机号或邮箱 |
| `deviceRef` | 尽量使用 HA Device Registry 的稳定本地引用 |
| `metric` | 必须来自已注册指标契约 |
| `valueFrom` | 首版支持 `state` 或指定数值属性 |
| `unit` | 固定规范单位，或从受信任的实体单位字段读取后转换 |
| `nativeIdFrom` | 可选；只有真正的测量 ID 才能使用，不能用属性集合冒充 |
| `observedAtFrom` | 可选；优先使用来源提供的测量时间 |
| `fallbackTime` | 使用 HA 状态时间时必须添加对应质量问题 |
| `provenanceType` | 明确是原始观察还是厂商派生 |
| `qualityIssues` | 记录映射本身已知的限制，如 `estimated` |

### 2.1 测量者登记

测量者（`subjectRef`）在 Options Flow 的「Manage subjects」中登记，映射只能从登记表选择，不再接受自由文本。

- 登记项是本地内部 ID，例如 `subject_local_1`；长度 2–64，只允许小写字母、数字、下划线、点和连字符。
- 姓名、手机号、邮箱、中文称呼等可识别个人的值会被表单拒绝；11 位以上的纯数字也不接受。
- 未显式登记时，默认项为 `subject_local_1`；升级旧配置时，映射里格式合法的本地 ID 会被视为已登记。
- 仍被映射引用的测量者不能删除；需要先修改或删除映射。
- 入站 `ingest_events` 服务写入的已规范化事件自带 `subjectRef`，不强制走登记表；社区集成仍应使用调用方自己的本地 ID，而不是个人身份信息。

## 3. 状态处理

仅处理映射选中的 `state_changed`：

1. 读取新状态及必要属性。
2. 忽略 `unknown`、`unavailable`、空值和非有限数值。
3. 验证并转换单位；不支持的单位应拒绝，不静默按数值原样保存。
4. 提取原生 ID、测量时间和测量者。
5. 构造 `HealthEvent`，添加映射版本及质量问题。
6. 幂等写入；重复事件只更新接入统计。
7. 持久化成功后更新数据源状态。

HA 重启后不默认回放 Recorder。需要历史导入时，应作为独立的“导入”操作展示时间来源、覆盖范围和重复风险。

## 4. 时间选择

优先级为：真实测量时间、日期级来源时间、HA 状态时间。

- `last_changed` 表示状态最后变化，不必然是测量发生时间。
- `last_updated` 可能因属性变化而更新，也不能自动等同于测量时间。
- 来源只有“某一天”时，映射必须生成 `precision: day`。
- 来源只有相对时间或本地化字符串时，应先由确定性解析器验证；失败则拒绝或降级并标记，不能猜测。

对只提供最新状态的设备，OpenHealthRouter 只能记录启用映射之后观察到的变化，无法保证捕获每一次相同值测量。

## 5. 米家体脂秤首条链路

优先使用现有 HA 集成，例如设备已被官方 Xiaomi Home / Xiaomi BLE 或用户已验证的第三方集成支持时，直接选择其实体。不要因为实体名称包含“小米”就假定属性结构一致，每类来源都需要独立映射和样例。

### 体重

- 指标：`body.weight`；
- 来源：`ha_entity`；
- 数据性质：`observation`；
- 单位：规范为 `kg`；
- 测量者：来自明确映射，自动归属不确定时添加 `subject_unconfirmed`。

### 体脂率与 BMI

- 指标分别为 `body.fat_percentage`、`body.bmi`；
- 数据性质为 `derived.vendor`，除非有明确证据表明是 OpenHealthRouter 自己计算；
- 添加 `estimated`；
- 保留厂商原始值和单位，不用“看起来更精确”的公式重算覆盖。

共享体脂秤无法可靠识别站立者时，宁可让事件等待用户确认，也不能把数据静默归到最近使用者。

## 6. bmc-e6-ha 适配器

bmc-e6-ha 不需要重写采集逻辑：适配器只读它已经写在实体上的属性。选择器是映射的 `adapter` 字段（默认 `entity-mapper`，选 `bmc-e6-ha` 才走本适配器），代码在 `custom_components/openhealthrouter/bmc_e6_ha.py`。

- 实体选择完全由映射的 `source_entity` 决定，适配器不写死任何来源实体 ID；选中的实体由用户在表单里挑，名字随设备名与翻译变化都不影响。
- 治疗类指标：`record_no` → `source.nativeId`；`source.integration` 固定为 `bmc-e6-ha`，与通道无关。
- 云端评分（`sleep.therapy_score`）固定按报告日去重：原生 ID 只取合法 `report_key`（`day:` + ISO 日期）或自拼 `day:{record_date}`；实体上的 `record_no` 可写入证据，**不得**进入 `source.nativeId`。同一报告日无论实体是历史形态（仅 `record_date`）还是现网形态（同时有 `record_no` 与 `report_key`），`eventId` 必须相同。
- 通道 `ble` / `cloud` / `mini_ble`（治疗实体）与 `day` / `card`（云端评分实体）只写入 `context.channel` 与 `evidence.rawAttributes.source`，**不进身份字段**。评分的来源值是 `day` 或回退值 `card`，不是 `cloud`。
- `record_date` → 观察日，事件恒为 `precision: day`。真机上两类实体的 `record_date` 都是纯 `YYYY-MM-DD`（集成层已剥掉 `T12:00:00`），适配器仍兼容带时间的写法，只取日期部分。
- 评分原生 ID 取值顺序：① 属性 `report_key`（只接受 `day:` + 合法 ISO 日期；空白、非字符串、`card` 这类固定值、`day:` 后日期非法均忽略）；② 自拼 `day:{record_date 的日期部分}`。`report_key` 与 `record_date` 不一致时身份以 `report_key` 为准，不静默纠正；无合法日键且缺 `record_date` 时按缺报告日跳过。上游可能新增的 `report_id` 暂不读取、不进身份（跨升级不稳定）。
- `newest_record_no` / `newest_record_date` 只表示设备最新记录，不替代当前记录的身份与日期。
- HA 中“最新一晚”的实体只是投影，不能代替完整历史事件。

注册表已登记瑞迈特类睡眠治疗需要的四个日汇总指标（见 `docs/health-event.md` 的指标表）：`sleep.apnea_hypopnea_index`、`sleep.therapy_duration`、`sleep.therapy_leak_rate`、`sleep.therapy_score`。映射示例（合成实体名）：

```json
{
  "mappingId": "sensor.synthetic_bmc_e6_ahi::sleep.apnea_hypopnea_index",
  "sourceEntity": "sensor.synthetic_bmc_e6_ahi",
  "subjectRef": "subject_local_1",
  "metric": "sleep.apnea_hypopnea_index",
  "unit": "events/h",
  "adapter": "bmc-e6-ha",
  "deviceRef": "device_local_1",
  "provenanceType": "observation"
}
```

选中 `bmc-e6-ha` 后，表单会自动写入 `nativeIdFrom: attributes.record_no` 与 `observedAtFrom: attributes.record_date`；这两个属性名属于来源契约，不需要用户手填，运行时也不会改用映射里的其它时间来源。

### 去重与设备隔离

同一设备、同一治疗 `record_no`、同一指标经 BLE、云端和 mini-agent 重复到达时，`eventId` 相同，store 记为重复而不是新建；通道、数值和到达时间都不参与身份。评分按同一报告日的日键折叠，`day` / `card` 等同日只入库一条。不同设备必须配置不同的 `deviceRef`：设备引用参与身份，相同 `recordNo` 在不同设备下是两条事件。两台设备都不填 `deviceRef` 时同号记录会被当成同一条，因此多设备场景必须逐台填写。家里目前仅有一台设备时，多设备同号隔离无法在真机上验证，但合成测试已覆盖，部署侧仍须按台配置 `deviceRef`。

### 跳过规则

| 情况 | 原因码 | 说明 |
| --- | --- | --- |
| 缺 `record_no` | `native_id_missing` | 仅非评分指标；评分改用 `report_key` / 报告日键。绝不退回内容散列，否则同一记录的不同通道会被算成两个事件 |
| 缺 `record_date` | `time_unavailable` | 即使映射配了时间回退也不回退 `last_changed`，不补虚构时刻；评分也一样，`report_key` 不能替代报告日 |
| `record_date` 不可解析 | `time_not_parseable` | 只记录原因码，不带原始值 |
| 治疗时长为 0，或属性中的 `treatTime` / `treat_time_h` / `runTime` 为 0 | `record_empty` | 日期边界/次日占位记录，没有有效治疗数据 |

空占位记录按“无治疗时长”判断，而不是“指标恰好为 0”。bmc-e6-ha 在采集侧已用 `treatTime > 0` 跳过次日空记录，以免和真实的 0 AHI 夜晚无法区分；本适配器沿用同一信号。AHI、漏气率、评分等为 0 仍可能是有效读数，会入库。若实体属性带有 `treatTime`、`treat_time_h` 或 `runTime` 且为 0，则任何指标都跳过；三者按此优先级取第一个有效值。治疗实体本身不带 `treatTime` / `treat_time_h`（只有 `runTime` 秒数），空夜拦截已在采集侧完成，适配器把 `runTime == 0` 当作同一信号的第三顺位。

### 观察与派生分离

云端评分映射额外声明 `provenanceType: derived.vendor` 与 `qualityIssues: [estimated]`；原始 AHI、治疗时长、漏气率保持 `observation`。评分是独立指标与独立 `eventId`，写入评分不会改写或删除同一记录下的观察事件。

- 治疗时长、睡眠时长可用 `min` 上报，契约层换算为 `h` 并标记 `unit_converted`。
- bmc-e6-ha 的约 730 条热数据上限是采集侧缓冲，不是本仓存储上限：本仓只按事件追加，不做环形覆盖。

具体 BMC 字段表仍未完整定义：本仓只登记了上面的指标与单位。真机形状校对已完成两轮（脱敏摘要见 `docs/device-acceptance.md` §6）：治疗实体仍为 `ble` + `record_no`；评分实体已同时出现 `record_no` 与 `report_key=day:…`（`source=day`），适配器将评分身份固定为日键、`record_no` 只作证据，以避免部署前后同日分裂。空夜记录、治疗通道 BLE↔云端切换、多设备同号仍未在现网观察到，相关判定继续按合成约定，收在 `openspec/changes/bmc-e6-ha-adapter/` 的后续任务里。

## 7. Apple Health 日汇总（HA Companion 健康传感器）

HA Companion 会把 Apple Health 的日汇总值同步为 HA 实体（如 `sensor.<device>_steps`）。这类实体只提供“某一天的总量”，语义上是日汇总，因此用同一映射机制配置“实体 → 指标”，不需要新代码：

```json
[
  {
    "mappingId": "sensor.synthetic_phone_steps::activity.steps",
    "sourceEntity": "sensor.synthetic_phone_steps",
    "subjectRef": "subject_local_1",
    "metric": "activity.steps",
    "unit": "steps",
    "observedAtFrom": "attributes.measured_at"
  },
  {
    "mappingId": "sensor.synthetic_phone_resting_heart_rate::cardiac.resting_heart_rate",
    "sourceEntity": "sensor.synthetic_phone_resting_heart_rate",
    "subjectRef": "subject_local_1",
    "metric": "cardiac.resting_heart_rate",
    "unit": "bpm",
    "observedAtFrom": "attributes.measured_at"
  },
  {
    "mappingId": "sensor.synthetic_phone_sleep_duration::sleep.duration",
    "sourceEntity": "sensor.synthetic_phone_sleep_duration",
    "subjectRef": "subject_local_1",
    "metric": "sleep.duration",
    "unit": "h",
    "observedAtFrom": "attributes.measured_at"
  }
]
```

- 实体名是占位示例（`<device>` 由用户自己的 Companion 设备名决定）；文档、测试和向量里只用合成实体名与合成数值。
- 属性名以实际集成输出为准：示例用 `measured_at`，若实体只有日期字符串，就写成 `"2026-11-12"`，事件自动保持 `precision: day`。
- 同一天重复同步只产生一个 `eventId`（同一实体、值、观察日期），不会重复计数。
- Apple Health 的汇总值仍是设备侧派生的：若用户希望区分来源算法，可用 `qualityIssues: [estimated]` 标记；本仓不做医疗判断。
- 步数、静息心率、睡眠时长都是日汇总指标，必须声明观察时间属性，不能用 `last_changed` 代替。

## 8. 已实现口径（第 3–5 期）

- **时间**：优先取映射声明的属性；属性带偏移时换算到 HA 配置时区，不带偏移时按配置时区解释，纯日期保持日期级精度。回退到 `last_changed` 的事件强制带 `observed_time_from_ha_state`。
- **单位**：映射声明的单位在保存时按注册表**字面量**校验；运行时实体自带单位与映射单位归一后必须相同，不同即跳过（`unit_not_allowed`）。非规范单位由契约层换算为规范单位并标记 `unit_converted`。
- **接入状态**：三个投影传感器只含计数、最近摄入时间与原因码；状态、属性、`entity_id`、`unique_id` 均不得包含指标名、测量者或健康数值。
- **原因码**：跳过原因码是与契约质量代码不相交的闭集（10 个），只出现在日志与接入状态中。
- **转换器**：HA 实体映射是 `HaEntityConverter` 的第一个实现；`ingest_events` 服务使用 `NormalizedEventConverter`。转换失败返回原因码，不返回字段值。
- **入站写入**：管理员服务 `openhealthrouter.ingest_events` 接收 1–200 条已规范化事件，复用同一存储、契约校验和 `eventId` 幂等规则；响应只含计数与被拒记录的序号/原因码。
- **日汇总指标**：`aggregation == "daily"` 的指标保存时必须声明观察时间属性（`observed_date_required`），不允许只靠 `fallbackTime`；运行时该属性为空即跳过该事件（`time_unavailable`），即使同时配置了 `fallbackTime` 也忽略它，不回退 `last_changed`。事件取属性的报告日与 `precision: day`。
- **指标登记表**：类别、聚合语义、合理取值范围、规范单位与换算只在 `metrics.py` 声明；映射保存校验与契约范围校验都查同一张表，加指标不改核心代码。
- **只读查询**：管理员服务 `openhealthrouter.query_events` 按测量者、指标集合、时间范围与 `limit` 返回已存事件；只读，不改存储，单次上限 200 条。

## 9. 映射验收

每个来源映射至少需要以下 golden cases：

1. 正常数值、单位和测量时间生成预期事件。
2. 来源只给日期时不生成虚构时刻。
3. 不支持单位、缺失数值和不可用状态被明确拒绝。
4. 同一原生记录重复到达不产生新事件。
5. 映射版本变化不会意外重写历史事件。
6. 厂商派生值带有派生和估算标记。
7. 多人设备无法确认测量者时不会静默错误归属。
8. OpenHealthRouter 自身状态实体不会被再次摄入。
