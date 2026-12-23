# 项目结构文档 (Project Structure)

本文档说明 **MiHome Dashboard** 的整体架构、三容器编排方式、前后端目录职责及核心数据流，便于二次开发与维护。

---

## 1. 总体架构

项目采用 **Web 服务与高频采集进程解耦** 的三容器架构，以 TimescaleDB 作为唯一状态与时序存储中枢，并通过 PostgreSQL `LISTEN / NOTIFY` 实现低延迟实时推送与配置热重载。

```mermaid
flowchart LR
  subgraph Xiaomi["小米云服务 (cn / sg / de / us / ru / i2)"]
    OAuth["OAuth2 OpenAPI / MQTT 实时推送"]
    MiCloud["Mi Cloud RC4 API (扫码/密码/用电统计)"]
  end

  subgraph Docker["Docker Compose 三服务编排"]
    Collector["collector 容器\n高频批量轮询 + 预聚合刷新"]
    DB[("TimescaleDB (PG16)\nHypertable + 1m/1h/1d CAGG\n+ energy_hourly_rollups")]
    Web["web 容器\nFastAPI REST/WS + Vue 3 SPA"]
  end

  Browser["浏览器 WebUI\n拖拽看板 / ECharts / 导出中心"]

  OAuth <--> Collector
  MiCloud <--> Collector
  MiCloud <--> Web
  Collector -- "批量写入 + NOTIFY live" --> DB
  DB -- "NOTIFY config_changed" --> Collector
  DB <--> Web
  Web <-->|"HTTP API + WebSocket /ws/live"| Browser
```

### 三容器职责 (`docker-compose.yml` / `docker-compose.ghcr.yml` & `Dockerfile`)

| 服务 | 镜像 / 构建目标 | 核心职责 |
| --- | --- | --- |
| `timescaledb` | `timescale/timescaledb:latest-pg16` | 存储元信息（账号、家庭、设备、看板、电价）与时序采样数据，提供列式压缩与连续聚合视图。 |
| `web` | `ghcr.io/sctop/mihome-dashboard/web` / `Dockerfile` (`target: web`) | 启动时自动执行 `alembic upgrade head`，托管 FastAPI API、WebSocket 推送以及编译后的 Vue 3 静态页面。 |
| `collector` | `ghcr.io/sctop/mihome-dashboard/collector` / `Dockerfile` (`target: collector`) | 独立守护进程，按 `(账号, 区域)` 批量拉取 MIoT 属性并维护 MQTT 订阅、定时刷新小时能耗预聚合表；Web 重启不影响持续采集。 |

---

## 2. 仓库目录总览

```text
mihome-dashboard/
├── README.md                         # 项目简介与文档入口
├── Dockerfile                        # 4 阶段多目标构建 (frontend-build / backend-base / collector / web)
├── docker-compose.yml                # 生产三容器编排（本地源码构建）
├── docker-compose.ghcr.yml           # 生产三容器编排（直接拉取 GHCR 预构建镜像）
├── docker-compose.dev.yml            # 本地开发仅启动 TimescaleDB
├── .env.example                      # 环境变量模板（实际配置为 .env，已 gitignore）
├── .gitignore                        # 忽略 .env、data/、.venv、node_modules、构建产物等
├── docs/
│   ├── PROJECT_STRUCTURE.md          # 本文档：架构与目录详解
│   └── QUICK_START.md                # 快速部署与使用指南
├── data/                             # 运行时挂载目录（不入库，由 Docker 自动创建）
│   ├── timescaledb/                  # PostgreSQL / TimescaleDB 数据文件
│   ├── secrets/app_secret.key        # 自动生成的加密主密钥
│   └── spec_cache/                   # 本地缓存的 MIoT Spec JSON
├── backend/                          # Python 3.12 + FastAPI + SQLAlchemy Async 后端
│   ├── pyproject.toml                # 依赖与 pytest 配置
│   ├── alembic.ini                   # Alembic 迁移配置
│   ├── entrypoint.sh                 # Web 容器入口（自动迁移后启动 Uvicorn）
│   ├── alembic/                      # 数据库版本迁移脚本 (0001 ~ 0007)
│   ├── app/                          # 后端应用源码
│   └── tests/                        # 后端单元测试
└── frontend/                         # Vue 3 + TypeScript + Tailwind + ECharts 前端
    ├── package.json                  # 前端依赖与脚本 (dev / build / test)
    ├── vite.config.ts                # Vite 构建与开发代理配置
    ├── tailwind.config.js            # Tailwind 主题配置
    ├── tsconfig.json                 # TypeScript 编译配置
    └── src/                          # 前端应用源码
```

---

## 3. 后端目录详解 (`backend/`)

### 3.1 数据库迁移 (`backend/alembic/versions/`)

| 迁移版本 | 主要变更 |
| --- | --- |
| `0001_initial_schema.py` | 初始化核心表、`metric_samples` Hypertable（按天分区 + 7 天压缩 + 180 天保留策略）及 `1m` / `1h` / `1d` 连续聚合视图。 |
| `0002_fix_metric_roles.py` | 修正历史指标 `semantic_role` 自动识别映射。 |
| `0003_add_device_billing_enabled.py` | 为设备表增加 `billing_enabled`，允许精确勾选参与电费核算的设备。 |
| `0004_energy_calibration.py` | 增加电量校准与基数修正表结构，支持手动底数修正与小米云端统计自动校准。 |
| `0005_account_calibration_only.py` | 为账号增加 `calibration_only` 模式（仅用于电费校准、不参与采集与统计）并强化禁用隔离。 |
| `0006_home_device_enabled.py` | 为家庭与设备增加主开关 `enabled`，禁用后在采集、统计、看板与导出中全局隔离。 |
| `0007_energy_hourly_rollups.py` | 新增 `energy_hourly_rollups` 小时级能耗预聚合表，并将 TimescaleDB CAGG 设为 `materialized_only = false` 实现实时混合查询。 |

### 3.2 应用核心模块 (`backend/app/`)

```text
backend/app/
├── main.py                           # FastAPI 实例、路由挂载、Lifespan（PG NOTIFY 监听 + Demo 初始化）及 SPA 静态托管
├── cli.py                            # 命令行维护工具（如 reset-password 重置管理员密码）
├── core/
│   ├── config.py                     # pydantic-settings 环境变量加载与密钥持久化
│   └── security.py                   # Argon2 密码哈希、HttpOnly JWT 签发/校验、Fernet 凭据加密、登录限流
├── db/
│   ├── session.py                    # SQLAlchemy AsyncEngine 与会话工厂
│   ├── models.py                     # 全部 ORM 模型（账号/家庭/房间/设备/指标/虚拟分组/电价/校准/看板/预聚合等）
│   └── notify.py                     # PostgreSQL LISTEN/NOTIFY 封装（实时采样推送 & 配置热重载）
├── api/                              # REST & WebSocket 路由层（统一依赖 require_auth）
│   ├── deps.py                       # 鉴权依赖与当前上下文解析
│   ├── auth.py                       # 首次初始化向导、登录、登出、修改密码
│   ├── accounts.py                   # 小米 OAuth2 / 扫码 / 密码 / 2FA 绑定、多区同步、启用/禁用/仅校准切换
│   ├── devices.py                    # 家庭/房间/设备树查询、启用/采集/统计/计费开关、指标属性树与独立采样率
│   ├── metrics.py                    # 概览汇总、多曲线时序、同比对比、能耗电费、占比、状态时间轴、热力图、迷你折线批量接口
│   ├── groups.py                     # 虚拟聚合分组 CRUD（如全屋总功率、空调总功耗）
│   ├── dashboards.py                 # 多看板视图与自由网格布局持久化
│   ├── tariffs.py                    # 电价方案（单一/峰谷/阶梯/组合）及电费校准管理
│   ├── exports.py                    # 流式导出中心（元信息、行数预估、宽表/长表 CSV、JSON、能耗电费明细）
│   ├── system.py                     # 采集器心跳、TimescaleDB 存储统计、全局采集速率/间隙阈值、数据保留策略
│   └── ws.py                         # `/api/v1/ws/live` WebSocket 实时采样与采集状态广播
├── miot/                             # 小米 IoT 协议与双引擎适配层
│   ├── models.py                     # 内部统一设备/属性/区域数据模型与异常定义
│   ├── oauth_client.py               # 兼容 ha_xiaomi_home 的 OAuth2 授权、Token 刷新与 OpenAPI 批量请求
│   ├── mqtt_client.py                # 小米云端 MQTT 实时属性变更订阅客户端
│   ├── micloud_auth.py               # Mi Cloud 登录（扫码、密码、图形验证码、短信/邮箱二步验证）
│   ├── micloud_api.py                # Mi Cloud 接口（家庭/设备列表、批量属性读取、云端用电统计拉取）
│   ├── rc4.py                        # Mi Cloud 接口 RC4 加密与签名工具
│   ├── spec_registry.py              # MIoT Spec 拉取、本地磁盘缓存与核心语义指标智能识别
│   ├── sync_service.py               # 多区域（cn/sg/de/us/ru/i2）资产同步与增量入库
│   └── demo_provider.py              # 演示模式虚拟多区域设备与实时模拟遥测生成器
├── collector/                        # 独立高频采集守护进程
│   ├── main.py                       # 守护进程入口、信号优雅退出、PG NOTIFY 配置热重载监听
│   ├── scheduler.py                  # 按 (账号, 区域) 分片批量调度、指数退避限流熔断、周期刷新小时预聚合
│   └── writer.py                     # 批量高效写入 metric_samples、更新指标最新值并广播 NOTIFY
└── services/                         # 领域计算与查询服务层
    ├── query_service.py              # 自动降采样路由（raw / 1m / 1h / 1d CAGG）、同比、占比、虚拟运行时间轴、热力矩阵
    ├── rollup_service.py             # 小时级能耗预聚合计算（累计电量差值 + 功率梯形积分）与全局采集参数管理
    ├── tariff_service.py             # 单一/分时（支持跨午夜）/月年阶梯/组合电价精确核算与月末预测
    ├── calibration_service.py        # 手动底数校准与小米云端统计自动校准 provider
    ├── dashboard_service.py          # 默认预设看板布局初始化与视图管理
    └── export_service.py             # 多时区/多粒度流式 CSV（宽表/长表）、JSON 与电费明细导出引擎
```

### 3.3 后端测试 (`backend/tests/`)

- `test_api_schema.py`：校验 FastAPI 路由注册、OpenAPI Schema、采集模块导入与 Demo 生成器。
- `test_core_logic.py`：覆盖密码与凭据加解密、RC4 往返、OAuth 回调解析、MIoT Spec 分类、跨午夜分时与阶梯电价、小米云端电量解析、CAGG 路由与导出时区格式化。

---

## 4. 前端目录详解 (`frontend/src/`)

```text
frontend/src/
├── main.ts                           # 应用挂载（Pinia、Vue Router、Vue I18n）
├── App.vue                           # 根容器（全局认证守卫、Toast 宿主、命令面板、设备抽屉）
├── api/
│   ├── client.ts                     # 统一 fetch 封装（401 自动跳转、query 构建、流式下载）
│   └── client.test.ts                # API 客户端单元测试
├── router/index.ts                   # SPA 路由表（登录/初始化、看板、设备、详情、能耗、分析、时间轴、导出、设置）
├── i18n/index.ts                     # 中/英双语词典
├── styles/main.css                   # Tailwind 入口与深浅主题 CSS 变量定义
├── types/api.ts                      # 前后端共享 TypeScript 数据类型定义
├── stores/                           # Pinia 状态管理
│   ├── auth.ts                       # 登录态与初始化状态
│   ├── filters.ts                    # 全局顶栏筛选器（家庭/房间/时间范围/实时开关）
│   ├── realtime.ts                   # WebSocket 实时订阅、设备列表缓存、采集健康与存储统计
│   ├── dashboards.ts                 # 多看板视图与网格布局状态
│   ├── ui.ts                         # 深浅主题、紧凑/标准密度、Kiosk 轮播、侧边设备抽屉状态
│   ├── toast.ts                      # 全局操作反馈 Toast 队列
│   └── toast.test.ts                 # Toast Store 单元测试
├── utils/
│   ├── widgetImage.ts                # 通用组件截图引擎（支持 ECharts 与纯 HTML/SVG 卡片导出 PNG / 复制到剪贴板）
│   └── widgetScope.ts                # 组件级独立时间范围与作用域解析工具
├── layouts/
│   └── AppShell.vue                  # 左侧导航栏 + 顶栏全局筛选器 + Kiosk 全屏轮播外框
├── views/                            # 页面级视图
│   ├── SetupView.vue                 # 首次访问管理员密码设置向导
│   ├── LoginView.vue                 # 管理员密码登录页
│   ├── DashboardView.vue             # 主看板（多页签、grid-layout-plus 拖拽网格、组件库抽屉）
│   ├── DevicesView.vue               # 家庭/房间/设备三级树、启用/采集/统计/计费管理、虚拟分组
│   ├── DeviceDetailView.vue          # 单设备全量历史指标分析页
│   ├── EnergyTariffView.vue          # 电价方案配置、电费校准弹窗与分时段账单分析
│   ├── AnalyticsView.vue             # 多指标任意对比、同比分析与相关性探索
│   ├── TimelineView.vue              # 全屋开关/门窗/人体/功率负载状态甘特时间轴
│   ├── ExportView.vue                # 独立数据导出中心（时间/区域/设备树筛选、行数预估、多格式流式下载）
│   └── SettingsView.vue              # 小米账号绑定与状态管理、全局采集速率/间隙配置、数据保留与存储监控
└── components/
    ├── widgets/
    │   ├── DashboardWidgetCard.vue   # 9 类预置看板组件渲染、实时 WS 追加、单卡操作栏与全屏灯箱
    │   └── WidgetConfigModal.vue     # 三标签统一组件配置弹窗（作用域 / 数据源 / 样式与高级）
    ├── charts/                       # 封装的 ECharts / SVG 图表组件
    │   ├── EChartBox.vue             # ECharts 响应式容器、主题联动、点击下钻事件与 PNG 导出能力
    │   ├── LineAreaChart.vue         # 多曲线/面积/阶梯/堆叠图（峰谷标注、均值/阈值参考线、双轴）
    │   ├── EnergyBarChart.vue        # 周期能耗堆叠/分组柱图 + 电费折线 + 超限合并“其他”
    │   ├── ShareDonutChart.vue       # 环形/饼图/横向排行条形图 + 点击下钻
    │   ├── StateTimelineChart.vue    # 状态甘特时间轴（含功率阈值虚拟运行轨）
    │   ├── HeatmapChart.vue          # 日期×24h / 星期×24h 热力矩阵（支持色阶上下限锁定）
    │   └── SparklineMini.vue         # 轻量 SVG 迷你趋势微折线
    ├── accounts/AccountLoginModal.vue        # OAuth2 / 扫码 / 密码 / 验证码 / 2FA 绑定弹窗
    ├── devices/DeviceDrawer.vue              # 右侧滑出式设备实时详情抽屉
    ├── energy/EnergyCalibrationModal.vue     # 手动底数与小米云端统计自动校准弹窗
    └── common/
        ├── DeviceMetricTreePicker.vue        # 可搜索折叠设备-指标 / 设备树选择器
        ├── CommandPalette.vue                # `Ctrl/Cmd + K` 全局快速跳转面板
        └── ToastHost.vue                     # 全局成功/警告/错误浮动提示
```

---

## 5. 核心数据流说明

1. **高频采集与实时推送**：
   `collector` 按配置周期批量请求米家云端（并监听 MQTT 实时推送）→ 批量写入 `metric_samples` 并更新 `device_metrics` 最新值 → 通过 `PG NOTIFY mihome_metrics_live` 通知 `web` → `web` 经 `/api/v1/ws/live` 推送到浏览器 → 实时 KPI、设备卡片与折线图平滑追加最新点位。
2. **配置热重载**：
   用户在 WebUI 修改账号/家庭/设备开关或全局采集速度 → `web` 落库后发出 `PG NOTIFY mihome_config_changed` → `collector` 1 秒内重新加载调度表，无需重启容器。
3. **长跨度能耗快速查询**：
   `collector` 周期增量刷新 `energy_hourly_rollups`；查询区间耗电与电费时，服务层自动合并已落盘的小时预聚合与当前小时实时数据，再叠加用户配置的峰谷/阶梯电价与云端/底数校准偏移，实现大跨度报表秒级出图。
