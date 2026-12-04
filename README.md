# OpenHealthRouter

OpenHealthRouter 是一个本地优先的健康数据路由层。它复用 Home Assistant 已有的设备接入能力，把普通实体状态转换为带有来源、时间精度、质量和证据信息的 `HealthEvent`，保存到本地健康事件库，再由用户决定导出到哪里。

它不是一个新的设备接入平台，也不是医疗诊断系统。

> **项目状态：0.3.0 框架版。** 仓库已包含可安装的 Home Assistant custom integration、SQLite 事件库、实体映射、管理员 NDJSON 导出、确认后的 HMAC Webhook、入站批量写入服务与只读查询服务。指标登记表已覆盖体脂、睡眠治疗（瑞迈特类 AHI、治疗时长、漏气率、云端评分）与日汇总（步数、静息心率、睡眠时长）；真实体脂秤人工验收与发布验收尚未完成（见 [设备验收清单](docs/device-acceptance.md)），因此未标记 MVP。

## 当前能做什么

- 在 Home Assistant 中通过 Config Flow / Options Flow 登记家庭成员（本地 `subjectRef`）并配置实体映射，不要求手写 YAML。
- 只订阅用户明确选择的实体，把数值、单位、时间、来源和质量信息规范化为 `HealthEvent`。
- 使用本地 SQLite 幂等写入事件，支持修正链、查询、删除和备份。
- 由管理员流式下载 NDJSON，或经显式确认后投递到 HTTPS Webhook（HMAC-SHA256 签名）。
- 由其他集成调用管理员服务 `openhealthrouter.ingest_events`，批量写入已规范化的 `HealthEvent`；失败记录只返回序号与原因码。
- 由管理员服务 `openhealthrouter.query_events` 只读查询已存事件（测量者、指标、时间范围、条数上限）；它不改存储、不导出、不发网络请求。
- 默认不进行后台持续外发；失败后保留本地事件，由用户明确重试。

首版从启用映射后开始记录，不把 HA Recorder 历史自动回填为精确健康测量。数据库落点、备份与导出说明见 [隐私与安全](docs/privacy.md)。

## 为什么基于 Home Assistant

大量血压计、体脂秤、睡眠设备和环境传感器已经可以通过 Home Assistant Integration、ESPHome、MQTT 或 BLE 接入。OpenHealthRouter 不重复实现这些协议，而是补充 Home Assistant 通用状态模型没有完整表达的健康语义：

- 测量时间及其精度，而不只是实体最后变化时间；
- 测量者、设备、来源集成和原生记录 ID；
- 原始观察、厂商推算和用户修正之间的区别；
- 单位、测量上下文、质量问题和证据链；
- 按目标、指标、时间范围和数据层级控制导出；
- 去重、修正、删除和导出审计。

Home Assistant 继续负责设备接入、实体、展示和自动化；OpenHealthRouter 负责健康事件的治理与路由。

## 架构概览

```mermaid
flowchart LR
    A[HA 已有 Integrations] --> B[HA Entity Adapter]
    B --> C[Entity Mapping]
    C --> D[IngestConverter]
    E[其他集成 / 手工导入] --> F[ingest_events 管理员服务]
    F --> D
    D --> G[HealthEvent 校验与规范化]
    G --> H[(本地 HealthEventStore)]
    H --> I[NDJSON 导出]
    H --> J[用户确认后的 Webhook]
    H --> K[接入状态与投递审计]
    H --> M[query_events 只读查询]
    L[Export Policy] --> I
    L --> J
```

第一条可验证链路是：

```text
米家体脂秤
  → 现有 HA 集成提供 sensor.weight 等实体
  → OpenHealthRouter 实体映射
  → body.weight / body.fat_percentage HealthEvent
  → 本地事件库
  → 用户选择范围并导出 NDJSON 或 Webhook
```

体脂秤的体重作为设备观察保存；体脂率、BMI 等必须标记为厂商或映射器推算值，不能伪装成直接测量。

## 首版边界

首版以 **Home Assistant custom integration** 为唯一必需组件，不拆独立核心服务：

1. Config Flow / Options Flow 管理映射、家庭成员和目标，不要求用户修改 YAML。
2. 只订阅用户明确选择的 HA 实体，不扫描或接管其他集成。
3. 把数值、单位、时间、来源和质量信息规范化为 `HealthEvent`。
4. 使用本地 SQLite 保存事件，支持幂等写入、修正链、查询和删除。
5. 保留 HA Recorder 无法长期表达的原始属性和健康语义。
6. 支持用户主动触发 NDJSON 文件导出和 Webhook 导出。
7. 导出前按指标、时间范围、质量和是否包含原始属性等策略过滤，并记录不含健康值的审计信息。
8. 为其他集成提供管理员入站写入服务和转换协议，不开放匿名接口。

## 非目标

以下能力不属于当前核心交付，也不作为核心依赖：

- 不在核心绑定云 OCR，不访问真实医院门户，不承诺国内医院门户自动同步；
- 不替代 Home Assistant 的设备接入，实时设备面仍走 HA；
- 医院 PDF/OCR、检验名到 LOINC、专科设备协议留给社区或后续提案；
- FHIR / MCP 只保留接口边界与文档，不引入运行时 SDK；
- 不自动诊断、治疗建议或由大模型生成医学阈值；
- 不默认把健康数据发送给云端 AI，不做后台自动同步；
- 不为了未来可能的需求预置独立 Add-on、REST 服务、多租户权限或消息队列。

这些能力需要独立提案、验收和人工审批，不因出现在文档中而自动获得范围。

## 与相关项目的关系

- **HealthTracker**：后续作为移动端 Capture / Bridge / Consent Client，负责手工录入、OCR、HealthKit / Health Connect 和用户确认；不要求它直接适配多个 AI 服务。
- **bmc-e6-ha**：继续作为独立 HA 设备集成，后续通过 `IngestConverter` 输出统一事件。`recordNo` 仅作为设备内原生 ID，不能成为全局事件 ID。
- **外部 AI / MCP / FHIR / Webhook**：都是可替换消费者，不直接读取 SQLite 或 HA 内部状态。

## 仓库结构

```text
OpenHealthRouter/
├── custom_components/
│   └── openhealthrouter/   # HA Integration、映射、转换、存储与导出
├── contracts/              # HealthEvent schema
├── docs/                   # 架构、映射、隐私、SDK 与验收文档
├── examples/               # 合成数据的社区集成示例
├── openspec/               # 规格与变更记录
├── scripts/                # 契约检查
└── tests/                  # 单元、集成、存储与契约测试
```

`addon/` 只在未来确有独立部署需求时加入，不属于当前范围。

## 安装

### Home Assistant Marketplace（自定义仓库）

本集成**未**列入官方 Marketplace 目录；可通过自定义仓库从 GitHub 安装（Home Assistant 2026.11 起，原 HACS 集成发现能力并入 **Home Assistant Marketplace**）。

1. **设置 → Home Assistant Marketplace** → **自定义仓库**（Custom repositories）。
2. 添加仓库 `HerbertGao/OpenHealthRouter`（或完整 URL `https://github.com/HerbertGao/OpenHealthRouter`），类别选择 **Integration**。
3. 在 Marketplace 中找到 **OpenHealthRouter**，选择基于 **GitHub Release** 的版本并下载，然后按提示重启 Home Assistant。
4. **设置 → 设备与服务 → 添加集成**，搜索 **OpenHealthRouter** 并完成 Config Flow。

仓库需发布对应版本的 [GitHub Release](https://github.com/HerbertGao/OpenHealthRouter/releases) 后，Marketplace 才能拉取该版本；当前仍为 **0.3.0 框架版**（见文首项目状态），非 MVP。

手动安装：将 `custom_components/openhealthrouter/` 复制到 `<config>/custom_components/`，重启 HA。

## 完全 AI 编码

本项目完全由 AI 编写实现、测试、迁移和文档。技术栈以 HA 原生 Python、Pydantic、SQLite 和可执行契约为基础，采用 OpenSpec 规格驱动、小任务实现、自动质量门禁和独立 AI Review；人负责需求、高风险变更和发布审批。详见[技术栈与 AI 编码工作流](docs/technology-stack.md)。

## 文档

- [总体架构](docs/architecture.md)
- [技术栈与 AI 编码工作流](docs/technology-stack.md)
- [分期实施计划](docs/roadmap.md)
- [HealthEvent 模型](docs/health-event.md)
- [HA 实体映射](docs/entity-mapping.md)
- [社区集成 SDK](docs/integration-sdk.md)
- [隐私与安全](docs/privacy.md)
- [设备验收清单](docs/device-acceptance.md)

## 参考资料

- [Home Assistant 核心架构](https://contributors.home-assistant.io/architecture/core/)
- [Home Assistant 历史与 Recorder](https://contributors.home-assistant.io/architecture/core/history/)
- [Home Assistant Config Flow](https://developers.home-assistant.io/docs/config_entries_config_flow_handler)
- [Xiaomi BLE 集成](https://www.home-assistant.io/integrations/xiaomi_ble)
- [FHIR R4 Observation](https://hl7.org/fhir/R4/observation.html) 与 [Provenance](https://hl7.org/fhir/R4/provenance.html)：作为外部互操作参考，不直接作为内部存储模型。

## 支持矩阵

- Home Assistant Core >= 2026.10.x、Python >= 3.14.2
- manifest requirements 为 `pydantic>=2.12.2,<3` 区间（覆盖 HA 2026.2.3 与 2026.10.x 两个锁分叉），随 HA 内置 pydantic 升级自动兼容；hassfest 按最新 HA 约束校验
- 更低 HA 版本未验证：uv.lock 存在 HA/pydantic 双版本分叉（见 archived health-event-contract design D8），使用其他版本前需独立变更评估。

## 免责声明

OpenHealthRouter 用于个人健康数据整理与互操作，不是医疗器械，不提供诊断或治疗建议。数据异常、设备故障或导出问题不应被解释为医学结论。
