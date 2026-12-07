# Cuniculus — frp 穿透管理面板

A web panel for frp. Build tunnels from templates, generate config, reload without SSH.
给自己造的「私人樱花」：单用户 frp 管理面板，跑在 NAS，管同机的 frpc，
穿透走自备 VPS 上的 frps。为 MC 联机、NAS web 服务、内网设备远程访问而生。

## 当前状态

立项骨架版（M0）：登录鉴权、frpc 管理通道基座、CI 发版链已就绪；
隧道管理与 TOML 配置管线在后续版本提供。

## 快速开始（Docker）

```bash
mkdir cuniculus && cd cuniculus
# 下载 docker-compose.yml 后：
docker compose up -d
```

访问 `http://NAS的IP:8330`，初始密码为 `AUTH_PASSWORD` 环境变量所设。

| 环境变量 | 说明 | 默认 |
| --- | --- | --- |
| `AUTH_PASSWORD` | 初始访问密码（进入面板后可在设置中修改） | 空（免密模式） |
| `FRPC_ADMIN_URL` | frpc admin API 地址（同容器 127.0.0.1） | `http://127.0.0.1:7400` |
| `FRPC_ADMIN_USER` / `FRPC_ADMIN_PASS` | frpc admin API basic auth | `admin` / 空 |
| `DATA_DIR` | 数据目录（数据库、frpc.toml、密钥） | `/data` |

内嵌 frpc 版本与 VPS 端 frps 需保持同版（当前 0.72.0）。

## 许可证

本项目采用 [PolyForm Noncommercial License 1.0.0](LICENSE)，
仅限个人与非商业用途；第三方组件声明见 [THIRD_PARTY.md](THIRD_PARTY.md)。
