# Changelog

All notable changes to Cuniculus are documented in this file.

## [0.1.0-beta.8] - 2026-12-04

### Added

- 背景预设体系：出厂默认改为光斑背景（导航站同款 CSS 光斑与噪点纹理，零图片资产）；预设行含极光 / 糖果 / 日落 / 松林 / 深海 / 无背景（家族素材库 bg-assets 同清单）
- 预设配套主题色：选预设背景自动带出搭配主题色（缩略图右上角色点标识，可再单独改色）
- 光斑亮度：光斑背景下外观面板的滑块自动变为「光斑亮度」（60-140%），图片背景时仍为遮罩浓度；亮度与遮罩分别保存，跨设备同步

## [0.1.0-beta.7] - 2026-12-03

### Added

- 设置页新增「外观」面板：主题色（5 个预设 + 自定义色值 + 恢复默认，全应用按钮/胶囊/链接联动）、自定义背景图上传（前端自动压缩为 JPEG，保存于本地数据目录）与遮罩浓度调节；设置跨设备同步
- 关于块升级为自托管合规页：新增隐私政策与使用条款页面（按代码实际行为如实描述数据存储与出站连接），关于块链接组改为三行

### Changed

- frps 部署教程重写为零基础版：新增 SSH 登录详解（Windows/Mac 逐键说明）、Docker 安装、nano 编辑器保存退出操作、云防火墙安全组放行步骤与系统内防火墙排查
- 主题色变量体系拆分三档（accent / 提亮档 / 淡染档），自定义主题色时全量动态重算

## [0.1.0-beta.6] - 2026-12-03

### Added

- 内置 frps 部署教程：连接页 frps 连接面板新增「看部署教程」入口，按需加载图文教程（VPS 准备 / token 生成 / frps.toml 配置 / compose 部署 / 面板连接 / 安全清单 / 常见问题），含返回按钮

## [0.1.0-beta.5] - 2026-12-03

### Changed

- 新建隧道向导的协议类型（TCP/UDP）选中态改用主题色高亮（accent-weak 底 + accent 描边 + 深色文字），提升辨识度

## [0.1.0-beta.4] - 2026-12-03

### Changed

- 导航重做（Specus 定稿结构）：桌面侧栏 + 手机单行顶栏（导航横滚、文字不再被挤成竖排、版本号手机端隐藏、退出登录收纳为电源图标钮）
- 页面拆分：frps 连接 / frpc 进程 / 生成配置从设置页拆出，独立为「连接」页

### Added

- 「帮助」页：快速解决清单（四步排查）+ 五条常见问题折叠（恒橙箭头样式）
- 设置页新增面板密码修改（校验旧密码，修改后所有会话立即失效需重新登录）

## [0.1.0-beta.3] - 2026-12-03

### Added

- M1 MC 场景闭环：TCP/UDP 隧道新建向导（MC Java / MC 基岩 / SSH / RDP / 泰拉瑞亚模板预填端口）、编辑、删除、启停
- TOML 渲染管线：隧道清单 → 全量 frpc.toml 渲染（tomllib round-trip 校验）→ PUT /api/config → GET /api/reload，frpc 未运行时只落盘等启动生效
- frps 连接设置页：服务器地址 / 端口 / 认证 token（打码回显，留空保持）/ admin 凭据 / 默认回源 IP（容器隔离说明）
- frpc 进程管理：面板内启动 / 停止，启动后配置改动自动下发无需重启；启动失败原因透传
- 隧道卡：运行状态徽章（frpc /api/status 透传，出错原因上卡）、朋友连接地址胶囊一键复制（http 环境剪贴板降级）
- 日志页：frpc 日志尾部实时刷新 / 一键复制 / 导出（Specus 定稿件同款结构）
- 生成配置胶囊：当前完整 frpc.toml 兜底可查、可复制
- 远程端口冲突校验（同协议占用即拒）与端口范围校验；「生成配置」内含 allowPorts 提示的 frps 部署指南见 docs/frps-deploy.zh.md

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
