# 社区集成 SDK

本文面向希望把其他数据源接入 OpenHealthRouter 的集成作者。SDK 不是独立服务，也不提供第二套存储：所有事件仍然经过 HA 自定义集成 `openhealthrouter` 的契约校验和同一 SQLite 事件库。

## 1. 接入方式

当前提供两种入口：

1. **HA 实体映射**：数据源先在 HA 中产生实体，再由用户在 Options Flow 中配置映射。适合已有 HA 集成的设备。
2. **管理员服务 `openhealthrouter.ingest_events`**：调用方把已规范化的 `HealthEvent` 批量交给 OpenHealthRouter。适合导出文件、移动端桥接或其他连接器。

两种入口都复用 `HealthEvent`（Pydantic + JSON Schema）、`eventId` 幂等规则、SQLite 写入和状态投影。不要直接打开数据库文件，也不要自己实现去重。

## 2. 转换协议

`custom_components/openhealthrouter/converters.py` 定义了 `IngestConverter`：

```python
class IngestConverter(Protocol):
    kind: ClassVar[str]

    def convert(self) -> HealthEvent | ConversionSkip: ...
```

- `HaEntityConverter` 是第一个实现，包装既有 `map_state_to_event`。
- `BmcE6HaConverter`（`bmc_e6_ha.py`）是第二个实现：把 bmc-e6-ha 的 `record_no` / `record_date` / `source` 属性套到同一映射函数上，再补通道上下文与适配器标识。它不是通用 SDK，也不为其它设备预留抽象。
- `NormalizedEventConverter` 接收 camelCase 的 `HealthEvent` JSON。
- `converter_for(kind, record)` 按种类名构造转换器。`webhook_batch` 与已规范化事件同形；`fhir_bundle` 只保留种类名，**没有** FHIR 解析实现，也不引入 FHIR 运行时依赖。

新增来源时，优先复用 `NormalizedEventConverter` 的输入形状；确实需要不同记录格式时，再实现自己的 `IngestConverter` 并在 `converter_for` 中注册。转换失败必须返回 `ConversionSkip(原因码)`，不得把健康值放进异常消息或日志。

HA 实体类的专用适配器不走 `converter_for`：映射的 `adapter` 字段（`entity-mapper` 或 `bmc-e6-ha`，默认前者）决定 `ingestion.state_converter` 选哪个实现。第二个适配器的经验说明：真需要差异时，一条可选字段 + 一个具体类就够，不要提前抽公共基类。

## 3. 调用批量写入服务

服务仅管理员可调用，单次 1–200 条。数据是 camelCase 的 `HealthEvent` 对象：

```yaml
service: openhealthrouter.ingest_events
data:
  events:
    - schemaVersion: "1.0"
      subjectRef: subject_local_1
      metric: body.weight
      value: 70.1
      unit: kg
      observedAt:
        start: "2026-11-12T08:00:00+08:00"
        precision: second
        timezone: Asia/Shanghai
      recordedAt: "2026-11-12T08:00:01+08:00"
      source:
        kind: synthetic_bridge
        integration: synthetic_bridge
      provenance:
        type: observation
      quality:
        issues: []
```

响应只包含计数和被拒记录的序号/原因码：

```json
{
  "received": 3,
  "created": 2,
  "duplicates": 0,
  "rejected": [{"index": 2, "reason": "event_invalid"}]
}
```

原因码闭集见 `converters.py` 的 `CONVERSION_REASONS` 与 `mapping.py` 的 `REASON_CODES`。`event_invalid` 表示不满足契约；`record_not_object` 表示记录不是对象；`native_id_missing` 与 `record_empty` 是 bmc-e6-ha 适配器专用的跳过原因（缺原生记录号、空占位记录）。缺原生 ID 一律跳过，只有 bmc-e6-ha 的评分指标按报告日键（`report_key` 或 `day:{record_date}`）例外。

从 Python 集成调用时：

```python
events = [event.model_dump(mode="json", by_alias=True) for event in converted]
await hass.services.async_call(
    "openhealthrouter",
    "ingest_events",
    {"events": events},
    blocking=True,
)
```

## 4. 如何注册指标

指标注册表在 `custom_components/openhealthrouter/metrics.py`。新增指标是一个兼容变更，不需要升 `schemaVersion` 主版本，也不需要改映射或校验代码：

1. 在 `_specs()` 增加一条 `MetricSpec(metric, allowed_units, canonical_unit, category, aggregation, value_range)`。`category` 只能取 `CATEGORIES` 中的值；`aggregation` 取 `instant`（单次测量）或 `daily`（日汇总）；`value_range` 是 canonical 单位下的闭区间，只用于拦住明显非物理的值。
2. 需要非规范单位换算时，在 `_CONVERSIONS` 增加显式 `(metric, from, to) -> factor`；不要做隐式模糊匹配。
3. 新质量代码加入 `ISSUE_CODES`，并说明它表达的限制。
4. 在 `tests/fixtures/synthetic/vectors/` 增加接受/拒绝向量；接受向量由模型计算 `expected_id`，禁止手写。
5. 同步 `docs/health-event.md` 的指标表与 `contracts/health-event.v1.schema.json`（运行 `scripts/check_contracts.py --fix`）。

当前已注册指标：

| 指标 | 规范单位 | 可接受单位 | 聚合 |
| --- | --- | --- | --- |
| `body.weight` | `kg` | `kg`、`lb` | 瞬时 |
| `body.fat_percentage` | `%` | `%` | 瞬时 |
| `body.bmi` | `kg/m²` | `kg/m²` | 瞬时 |
| `sleep.apnea_hypopnea_index` | `events/h` | `events/h` | 日汇总 |
| `sleep.therapy_duration` | `h` | `h`、`min` | 日汇总 |
| `sleep.therapy_leak_rate` | `L/min` | `L/min` | 日汇总 |
| `sleep.therapy_score` | `score` | `score` | 日汇总 |
| `sleep.duration` | `h` | `h`、`min` | 日汇总 |
| `activity.steps` | `steps` | `steps` | 日汇总 |
| `cardiac.resting_heart_rate` | `bpm` | `bpm` | 日汇总 |

日汇总指标（`aggregation == "daily"`）的 HA 映射必须声明 `observedAtAttribute`，从来源属性读取报告日；保存时不允许只用 `fallbackTime` 回退到 HA 状态时间。契约对 canonical 单位下的数值做范围检查，超出注册表范围的事件被拒绝。

指标命名使用 `<领域>.<测量>` 的小写形式，例如 `body.weight`。复合测量（如血压）不属于当前注册表；需要时先提交 OpenSpec 提案，扩展组件语义后再实现。

## 5. 只读查询

管理员服务 `openhealthrouter.query_events` 返回已存事件，供本地脚本、仪表盘或二次开发读取，不替代存储层：

```yaml
service: openhealthrouter.query_events
data:
  subject_ref: subject_local_1
  metric: [body.weight]
  since: "2026-11-01T00:00:00+08:00"
  until: "2026-11-30T00:00:00+08:00"
  limit: 50
response_variable: result
```

```json
{
  "events": [{"eventId": "evt_...", "subjectRef": "subject_local_1", "metric": "body.weight", "value": 72.4}],
  "returned": 1,
  "total": 1,
  "limit": 50
}
```

- 只读：不写存储、不做导入或导出、不发网络请求；
- 仅管理员可调用，且必须接收响应；
- `limit` 为 1–200（默认 50），`since`/`until` 必须带时区，未知指标被拒绝；
- 服务按观察时间倒序返回，`total` 是同一筛选条件下的总数，超过 `limit` 时用更窄的时间窗而不是翻页；
- 响应是完整的 camelCase 事件（含测量者、设备引用与原始属性），只能留在本地管理员上下文。对外输出仍走导出层级开关。

## 6. 契约与隐私红线

- 只能通过 `HealthEvent.model_validate` 构造事件。不要拼 SQL、不要跳过 Pydantic 校验、不要手写 `eventId`（模型会校验输入与自算值一致）。
- 不要用姓名、手机号、邮箱或设备序列号作为 `subjectRef`；使用调用方自己的本地内部 ID。HA 映射的测量者需要在 Options Flow 登记。
- 不要在日志、响应或异常中输出健康值、请求体、URL 或密钥。
- 不要新增后台自动外发。导出必须经过现有管理员视图或显式确认的 Webhook。
- 不要在核心引入云 OCR、医院门户抓取或 FHIR SDK。相关能力需要独立提案。
- 示例、测试和向量只能使用 `tests/fixtures/synthetic/` 约定的虚构数据。

## 7. 第二个设备适配器样板

`examples/synthetic_bmc_e6_ha_converter.py` 演示 `BmcE6HaConverter`：同一设备、同一 `record_no` 的同一指标经 `ble` / `cloud` / `mini_ble` 到达时得到同一个 `eventId`，通道只进 `context.channel`。适配器约定、跳过规则与设备隔离见 `docs/entity-mapping.md` §6；真机验收仍未完成，向量全部为合成数据。

`examples/synthetic_apple_health_converter.py` 演示一个只读导出文件的转换器：合成记录只有日期，因此事件使用 `precision: day`，`source.kind` 为 `apple_health_export`。它不是生产集成，也不读取真实 Apple Health 导出。

样板的意义是证明 `HealthEvent` 与入站服务不只服务于 HA 实体；接入真实来源前，仍需用合成向量覆盖边界，并确认解析器和数据授权。
