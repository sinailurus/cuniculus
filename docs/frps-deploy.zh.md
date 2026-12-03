# frps 服务端部署指南（VPS 侧，一次性）

> frp 版本锁定 **0.72.0**，必须与 Cuniculus 镜像内嵌的 frpc 同版。
> 部署完成后，回到面板「设置 → frps 连接」填地址和 token，「启动」即可。

## 1. 准备

- 一台有公网 IP 的 VPS（已装 Docker）；
- 到云厂商防火墙 / 安全组放行：`7000/tcp`（frps 主端口）+ 隧道要用的远程端口段（见 frps.toml 的 allowPorts）；
- **不要**放行 7500（frps dashboard，只给本机回环用）。

## 2. 生成 token

```bash
openssl rand -hex 16
```

把输出填进下面 frps.toml 的 `auth.token`（面板「frps 连接」里也要填同一个）。

## 3. 部署

在 VPS 上建目录 `/opt/frps`，放入本目录的 `frps-compose.yml` 和下面的 `frps.toml`：

```toml
# /opt/frps/frps.toml
bindPort = 7000

auth.method = "token"
auth.token = "换成上面 openssl 生成的值"

# 端口白名单：只允许这些远程端口被穿透（收紧暴露面，务必按需修改）
allowPorts = [
  { single = 25565 },   # MC Java
  { single = 19132 },   # MC 基岩
  { single = 2222 },    # SSH
  { start = 30000, end = 31000 },  # 临时/扩展段，按需删改
]

# dashboard 只听回环：要看面板就 ssh -L 7500:127.0.0.1:7500 上去开
webServer.addr = "127.0.0.1"
webServer.port = 7500
webServer.user = "admin"
webServer.password = "换成一个强密码"
```

```bash
cd /opt/frps && docker compose up -d
docker logs frps --tail 20   # 看到 "frps started successfully" 即成
```

## 4. 验证

1. Cuniculus 面板 → 设置 → frps 连接：地址填 VPS IP、端口 7000、token 同上，保存；
2. 点「启动」frpc，状态徽章变「运行中」；
3. 隧道卡出现连接地址胶囊，MC 里多人游戏添加 `VPS_IP:25565` 联机即验收。

## 安全条目（都是实打实的暴露面）

- `allowPorts` 是唯一端口闸门：不开的端口一个都不要放行；
- token 用强随机（上面 openssl），别用弱口令；
- frps dashboard 只听 127.0.0.1，公网不开 7500；
- frps 与 frpc 版本必须一致（当前 0.72.0），升级时两边一起升；
- 不用的隧道在面板里「停用」，配置自动下发，无需上服务器改。
