# 快速使用指南 (Quick Start)

本指南帮助你在 5 分钟内完成 **MiHome Dashboard** 的本地 Docker 部署、小米账号绑定、电费校准与看板自定义，同时提供本地开发与常用运维命令。

---

## 1. 环境准备

### Docker 部署（推荐）
- Docker Engine 24+ 与 Docker Compose v2 (`docker compose`)
- 可访问互联网以拉取基础镜像与请求小米 IoT 云端接口

### 本地源码开发（可选）
- Python 3.11+（推荐 3.12）
- Node.js 20+ 与 npm
- Docker（用于运行本地开发用 TimescaleDB）

---

## 2. Docker Compose 一键部署

### 步骤 1：准备环境变量

```bash
cp .env.example .env
```

按需编辑 `.env`（Windows 可用记事本或 VS Code 打开）：

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `WEB_PORT` | `8080` | WebUI 与 API 对外映射端口（若冲突可改为如 `8865`） |
| `IMAGE_TAG` | `latest` | 使用 `docker-compose.ghcr.yml` 拉取 GHCR 镜像时的标签（如 `latest`、`main`、`1.0.0`、`sha-xxxxxxx`） |
| `POSTGRES_DB` | `mihome_dashboard` | TimescaleDB 数据库名 |
| `POSTGRES_USER` | `mihome` | 数据库用户名 |
| `POSTGRES_PASSWORD` | `mihome_change_me_please` | **强烈建议修改**为自定义强密码 |
| `APP_SECRET_KEY` | *(留空)* | 凭据加密与 JWT 密钥；留空会自动生成并持久化到 `./data/secrets/app_secret.key` |
| `TZ` | `Asia/Shanghai` | 时区（影响日志、分时电价判定及默认导出时区） |
| `DEFAULT_POLL_INTERVAL_SEC` | `5` | 初始默认采集周期（秒），部署后可在 WebUI 设置页统一调整 |
| `MIOT_BATCH_SIZE` | `80` | 单次云端批量拉取的最大属性数 |
| `DEMO_MODE` | `false` | 设为 `true` 可在未登录小米账号时自动生成多区模拟设备与实时 5s 演示数据 |

> [!NOTE]
> 管理员登录密码**不在 `.env` 中配置**，而是在首次打开 WebUI 时通过引导页安全设置（Argon2 哈希存储）。

### 步骤 2：启动服务

#### 方式 A：直接拉取 GHCR 预构建镜像（推荐）

支持 `linux/amd64` 与 `linux/arm64`，无需本地编译前端与后端：

```bash
docker compose -f docker-compose.ghcr.yml up -d
```

> [!TIP]
> 在 NAS / 服务器上部署时，无需克隆整个仓库：只需下载 `docker-compose.ghcr.yml`（可按需重命名为 `docker-compose.yml`）与 `.env.example`（重命名为 `.env`）放到同一目录即可启动。目录挂载与 `docker-compose.yml` 完全一致，已有本地构建部署可直接切换。

#### 方式 B：从本地源码构建并启动

```bash
docker compose up -d --build
```

查看运行状态，确认 `mihome-timescaledb`、`mihome-web` 为 `healthy`，`mihome-collector` 为 `Up`：

```bash
docker compose -f docker-compose.ghcr.yml ps
# 若使用本地构建部署，直接运行：docker compose ps
```

---

## 3. 首次使用流程

在浏览器打开 `http://localhost:8080`（若修改了 `WEB_PORT` 请替换为对应端口）：

### 第 1 步：初始化管理员密码
首次访问会自动进入初始化引导页，设置管理员密码后自动登录。

### 第 2 步：绑定小米账号（或开启演示模式）
前往左侧菜单 **「系统与账号设置」→「绑定新小米账号」**：

- **方式 A：官方 OAuth2 授权登录（推荐）**
  - 兼容 Home Assistant 官方 `xiaomi_home` 接入方式，支持云端 MQTT 实时属性推送，风控风险最低。
  - 点击生成授权链接并在浏览器完成小米登录；若部署在 NAS / Docker 内网无法自动回调，直接将跳转后的完整回调 URL 粘贴回弹窗即可完成绑定。
- **方式 B：小米云账号登录（扫码 / 密码 + 验证码 / 2FA）**
  - 支持米家 App 扫码登录或账号密码登录，自动处理图形验证码与短信/邮箱二次验证。
  - 若已有 OAuth2 账号负责高频采集，还可为小米云账号勾选 **「仅用于电费校准」**，使其不参与采集器轮询，仅作为电费校准页面读取小米云端官方月/日用电统计的数据源。
- **体验模式**：不想立即绑定账号时，可直接点击「一键体验演示数据」预览完整实时看板。

系统会自动探测所绑定账号在 `cn`、`sg`、`de`、`us`、`ru`、`i2` 等区域的家庭与设备，并拉取 MIoT Spec 智能预选功率、电量、温湿度、开关状态等核心指标。

### 第 3 步：管理家庭、设备与采集指标
前往 **「设备与采集管理」**：
- 支持在 **家庭** 与 **设备** 两级一键启用/禁用（禁用后全局停止采集并不再参与统计与导出）。
- 展开任意设备可按属性单独开关 **采集 (`poll`)**、**统计 (`stats`)**、**计费 (`billing`)**，并可自定义单设备或单指标采样频率。
- 可创建 **虚拟聚合分组**（例如将多台空调或全屋计量插座聚合成一条“全屋实时总功率”曲线）。

### 第 4 步：配置电价与电费校准
前往 **「能耗与电费」**：
1. 在 **电价方案** 中选择单一电价、峰平谷分时电价（支持跨午夜时段）、月/年阶梯电价或分时+阶梯组合。
2. 点击 **电费校准**：可手动录入基准电量底数修正，或直接选择已绑定的小米云账号自动拉取米家官方云端统计值完成校准。

### 第 5 步：自定义看板与导出数据
- **首页看板**：点击右上角 **「编辑布局」** 可拖拽缩放组件、添加/复制组件，或点击任意组件齿轮打开三标签配置面板（自定义独立家庭/房间/时间范围、数据源、阈值、图表形态等）。非编辑状态下支持单卡刷新、**一键复制 PNG 到剪贴板**、**保存 PNG** 及 **全屏放大查看**。
- **数据导出中心**：前往 **「数据导出」**，独立选择时间范围、家庭/房间、折叠设备指标树、导出时区与聚合粒度，先预估数据行数，再一键流式导出 CSV（宽表/长表）、JSON 或能耗电费明细。

---

## 4. 本地开发与测试

### 启动开发环境

```bash
# 1. 启动开发用 TimescaleDB（暴露 5432 端口）
docker compose -f docker-compose.dev.yml up -d

# 2. 启动后端 API 与独立采集进程
cd backend
python -m venv .venv
# Linux/macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# 另开终端（同样激活 .venv）启动高频采集器：
python -m app.collector.main

# 3. 启动前端开发服务器（默认代理 /api 到 localhost:8000）
cd ../frontend
npm install
npm run dev
```

### 运行代码检查与单元测试

```bash
# 后端 Lint & 单元测试
cd backend
ruff check app tests --select E,F,W --ignore E501
pytest -v

# 前端单元测试 & 类型检查构建
cd frontend
npm test
npm run build
```

---

## 5. 常用运维命令

### 重置忘记的管理员密码

```bash
docker compose exec web python -m app.cli reset-password
```

### 更新服务

#### 使用 GHCR 预构建镜像直接拉取更新

```bash
# 全量拉取最新镜像并更新（会自动保留 ./data 中的数据库与密钥）
docker compose -f docker-compose.ghcr.yml pull
docker compose -f docker-compose.ghcr.yml up -d

# 仅更新前端或 Web API（不中断 collector 持续采集）
docker compose -f docker-compose.ghcr.yml pull web
docker compose -f docker-compose.ghcr.yml up -d --no-deps web
```

#### 本地源码构建方式更新

```bash
# 仅更新前端或 Web API（不中断 collector 持续采集）
docker compose up -d --build web

# 全量更新 Web 与 Collector
docker compose up -d --build
```

### 查看服务日志

```bash
docker compose logs -f web
docker compose logs -f collector
```

### 调整全局采集速率与数据保留策略
- 前往 WebUI **「系统与账号设置」** 可统一修改全局采集间隔（如 `5s` → `10s` / `30s`）、功率积分最大间隙阈值，以及原始 5s 采样数据的自动清理天数（默认 180 天，可设为永久保留）与压缩周期。
- 所有持久化数据与密钥均位于项目根目录的 `./data/` 下，定期备份 `./data/timescaledb` 与 `./data/secrets` 即可完整保留历史数据与账号凭据。
