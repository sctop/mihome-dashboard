# MiHome Dashboard

一套面向本地 Docker 部署的 **米家高频数据采集（默认 5s）与 TimescaleDB 可视化遥测看板**，基于 **FastAPI + TimescaleDB + Vue 3 + TypeScript + ECharts** 构建。

---

## 核心功能

- **双引擎小米账号接入与多区隔离**
  - 支持官方 **OAuth2 网页授权 + 云端 MQTT 实时推送**（推荐，低风控）以及 **Mi Cloud 扫码 / 账号密码 / 验证码 / 2FA** 登录。
  - 支持多账号并发绑定、中/国际区（`cn / sg / de / us / ru / i2`）自动识别、家庭与设备级启用/禁用，以及小米云账号「仅用于电费校准」模式；凭据加密落盘。
- **解耦高频采集与 TimescaleDB 专业存储**
  - 独立 `collector` 守护进程按 `(账号, 区域)` 批量合并拉取属性并支持指数退避限流；Web 重启不中断采集，WebUI 配置变更秒级热重载。
  - 原始采样写入 TimescaleDB Hypertable（自动分区、列式压缩、可配保留周期），配合实时连续聚合视图（`1m / 1h / 1d`）与小时级能耗预聚合表，兼顾 5s 精细钻取与大跨度毫秒查询。
- **全自由拖拽看板与 9 类精细化组件**
  - 支持多看板页签、`grid-layout-plus` 自由拖拽缩放、Kiosk 大屏轮播、深浅主题与中/英双语。
  - 内置 **实时曲线/面积图、周期能耗柱图、能耗占比图、状态甘特时间轴（含功率阈值虚拟运行轨）、24h/星期热力矩阵、KPI 卡片、电费汇总卡、采集健康卡、设备实时快览矩阵** 9 类组件；支持单卡独立作用域覆盖、阈值变色、同比叠加、全屏放大以及 **全组件一键保存 PNG / 复制图片到剪贴板**。
- **精细化电费核算与云端校准**
  - 支持按设备勾选计费，内置单一、跨午夜峰平谷分时、月/年阶梯及组合电价核算与月末电费预测。
  - 支持手动基准底数修正及基于小米云端用电统计的自动校准。
- **独立数据导出中心与安全保护**
  - 支持独立时间范围、家庭/房间与折叠设备指标树筛选、自定义时区、行数预估及流式导出 CSV（宽表/长表）、JSON 与能耗电费明细。
  - 首次访问引导设置管理员密码（Argon2 哈希 + HttpOnly JWT + 登录防暴破限流）。

---

## 极速启动

### 方式一：直接拉取 GHCR 预构建镜像（推荐，支持 `amd64` / `arm64`）

```bash
cp .env.example .env
docker compose -f docker-compose.ghcr.yml up -d
```

后续拉取最新镜像更新：

```bash
docker compose -f docker-compose.ghcr.yml pull
docker compose -f docker-compose.ghcr.yml up -d
```

> 无需克隆整个仓库时，仅下载 `docker-compose.ghcr.yml` 和 `.env.example`（重命名为 `.env`）即可直接部署。

### 方式二：本地源码构建

```bash
cp .env.example .env
docker compose up -d --build
```

启动后访问 `http://localhost:8080` 完成首次管理员密码设置即可使用。

---

## 相关文档

- **[快速使用指南 (Quick Start)](docs/QUICK_START.md)**：环境变量说明、Docker 部署、账号绑定、电费校准、本地开发及运维命令。
- **[项目结构文档 (Project Structure)](docs/PROJECT_STRUCTURE.md)**：系统架构图、三容器职责、数据库迁移记录、前后端完整目录说明与核心数据流。
