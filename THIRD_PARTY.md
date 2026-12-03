# 第三方组件声明

Cuniculus 捆绑并使用了以下第三方组件，在此致谢。

## frp（frpc）

- 来源：<https://github.com/fatedier/frp>
- 版本：随镜像构建锁定（见 Dockerfile 中的 `FRP_VERSION`，需与 VPS 端 frps 保持同版）
- 许可协议：Apache License 2.0
- 用途：内网穿透客户端（本镜像内嵌其二进制）
- 许可文本：<https://github.com/fatedier/frp/blob/dev/LICENSE>

frp 是 fatedier 及其贡献者的产品。本项目是独立的第三方管理面板，
与 frp 官方无隶属或背书关系。frp 及相关标志为其作者的商标，
本项目中对其的引用仅用于说明兼容性。

## Python 依赖

| 组件 | 许可协议 |
| --- | --- |
| FastAPI | MIT |
| Uvicorn | BSD-3-Clause |
| python-multipart | Apache-2.0 |
