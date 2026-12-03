# Changelog

All notable changes to Cuniculus are documented in this file.

## [0.1.0-beta.2] - 2026-12-03

### Fixed

- 默认端口从 8321 改为 8330，对齐家族端口序列（SubDeck 8300 / Fiscus 8310 / Specus 8320 / Cuniculus 8330）：Dockerfile（EXPOSE / HEALTHCHECK / CMD）、docker-compose 示例与 README 同步更新

## [0.1.0-beta.1] - 2026-12-03

### Added

- 立项骨架（M0）：FastAPI 面板 + 静态前端单容器，与 frpc 子进程同容器运行（内嵌 frpc 0.72.0，Apache-2.0，声明见 THIRD_PARTY.md）
- 登录鉴权：密码登录 + 签名 Cookie 会话（Specus 密码模块同构），登录限速（单 IP + 全局两级），AUTH_PASSWORD 初始密码
- frpc 管理通道基座：admin API 探测（healthz / status）、子进程启停、数据目录已有配置时随容器自动拉起，admin API 不可达时降级为只读面板不硬崩
- 数据层：SQLite（WAL）存设置与隧道清单表（隧道 CRUD 在后续版本）
- UI 基座：登录页 + 玻璃主壳（css-kit 三档玻璃定稿配方）+ 关于块（PolyForm NC 1.0.0 与第三方声明入口）
- CI：三道门禁（verify-version ∥ unit-tests ∥ e2e）全绿后发布 amd64/arm64 双架构镜像到 Docker Hub
