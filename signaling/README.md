# 桌宠 IPv6 直连实验

右键桌宠，打开「设置 → 局域网与互信 → IPv6 直连（实验）→ 打开直连」。无需开启局域网穿屏，也不会给局域网设备增加互信授权。

1. 两台电脑都运行内置协商服务地址和公共证书的新版桌宠，无需准备配置文件或手动安装证书。双方需要能访问 IPv4 协商服务，并有可路由的公网 IPv6。
2. 一端点击「创建邀请」，把 26 位邀请码通过可信渠道发给另一端。邀请码从创建起有效 5 分钟，只能匹配一位好友。持有码的人可以抢先加入，不要在公开群里发送。
3. 另一端粘贴邀请码，点击「加入」。看到「已直连」后可以互发文字。选择「发送文件」后，接收方看到文件名、大小，选择保存目录才会开始接收。同名文件另存为带编号的副本。
4. 点击「断开」或关闭直连窗口即结束本次会话。单独关闭桌宠设置不影响传输。中断后需要重新邀请并重新发送，当前每次限一个普通文件，最大 1 GB。

| 位置 | 协议与端口 | 用途 |
| --- | --- | --- |
| 协商服务器 | IPv4 TCP 45940 入站 | HTTPS 健康检查和配对，测试时可将来源限制为两台电脑的公网出口 IP |
| 两台电脑 | IPv6 TCP 45941 | 加入方先拨号，失败后创建方反向拨号。至少一台电脑及其上游路由器允许来自对方的入站连接即可 |

服务器无需开放 45941。能创建邀请但直连超时时，请检查两端的 IPv6 路由、VPN、系统防火墙和光猫或路由器的 IPv6 入站规则。只放行测试所需端口，尽可能将来源限制为好友的地址。两端都无法接收入站时，本次连接失败，没有中继兜底。

## 服务器可以看到什么

服务只接受 `GET /health` 和 `POST /v1/meet`。后者正文上限 512 字节，只接收房间摘要、双方角色、IPv6 地址、端口、临时证书标识和认证码。服务器能看到请求来源 IP 和上述信息，房间保存在内存中，首次创建 300 秒后过期，后台每 5 秒清理。服务不记录请求正文，不接受文件名、聊天正文或上传请求。

邀请码在本机随机生成。双方用它核对地址和临时证书标识，直连时再用 TLS 1.3 互相验证证书。每次邀请使用新身份。双方会看到对方的公网 IPv6。匹配后客户端停止轮询，聊天、文件邀请、文件内容、SHA-256 校验和保活消息全部走同一条直连套接字。聊天仅在当前窗口显示，不做离线投递。

## 常驻协商服务

服务器使用 Ubuntu 24.04 自带的 Python 3.12 和 OpenSSL。先在 `/opt/deskpet-signaling` 准备单独的 `cert.pem` 和 `key.pem`，证书的 SAN 应包含服务器公网 IPv4，私钥由 root 持有，权限为 600。服务通过 systemd 的凭据机制读取私钥，仅允许绑定 IPv4 TCP 45940。保留现有站点、反向代理和防火墙的配置。

在服务器的仓库根目录执行以下命令。若原来用 `start-trial.sh` 运行临时实例，先用 `sudo systemctl stop deskpet-signaling.service` 停止它。切换时未完成匹配的邀请码会失效。

```sh
sudo install -o root -g root -m 644 signaling/server.py /opt/deskpet-signaling/server.py
sudo install -o root -g root -m 644 signaling/deskpet-signaling.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now deskpet-signaling.service
systemctl is-enabled deskpet-signaling.service
systemctl status deskpet-signaling.service
```

服务随系统启动。进程退出后，[systemd](https://manpages.ubuntu.com/manpages/noble/man5/systemd.service.5.html) 等待 5 秒再启动它。管理员用 `systemctl stop` 主动停止时不会触发自动重启。更新代码后执行 `sudo systemctl restart deskpet-signaling.service`，可用 `openssl x509 -in /opt/deskpet-signaling/cert.pem -noout -dates -fingerprint -sha256` 检查证书有效期和指纹。

## 内置地址与证书维护

源码和各平台安装包共用[内置协商地址与公共证书](../deskpet/network/signaling_endpoint.py)，仅在用户创建或加入邀请时连接 `https://124.221.31.202:45940`。客户端在独立的 TLS 1.3 上下文中验证证书和 IP 地址，不修改系统证书库，也不读取旧版 `deskpet-signaling.json`。校验失败时请先检查系统时间和桌宠版本。

当前证书有效期至 2027 年 12 月 20 日 13:48:27 UTC。维护者应在到期前通过已验证的管理通道核对新证书的 IP 和 SHA-256 指纹，更新内置公共证书与 `tests/test_direct.py` 的指纹断言，并提前发布兼容新证书的客户端。仅信任旧证书的客户端在换证后需要更新。私钥始终留在服务器上。

## 本地验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_signaling.py'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_direct*.py'
```

自动化测试使用本机套接字或模拟协商，不依赖公网。实际跨网络验收还需要两台电脑分别连接不同的网络，互发文字，并测试文件的接受、拒收和断开。
