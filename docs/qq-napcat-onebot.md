# QQ 接入推荐方案：NapCatQQ / qbot / OneBot

推荐直接双击项目根目录的 `start.bat`，然后在本地控制台的“NapCat”页面完成安装、扫码、自动配置、重启和连接测试。下面的命令行步骤作为手动排障方式保留。

QQ 侧建议不要把协议接入、大模型回复、业务逻辑写在同一个程序里。更稳的拆法是：

```text
QQ / NTQQ
  -> NapCatQQ 或 qbot 这类 QQ 接入层
  -> OneBot v11 HTTP webhook
  -> 本项目 /webhook/onebot
  -> 统一消息模型
  -> LLM API
  -> OneBot 主动发送消息
```

## 图片和语音消息

本项目会把生成结果转换成 OneBot v11 消息段：

```json
{"type":"image","data":{"file":"file:///C:/.../generated.png"}}
{"type":"record","data":{"file":"file:///C:/.../generated.mp3"}}
```

NapCat 支持图片和语音的本地路径、URL 或 Base64。默认使用本地绝对文件 URI，因此 QQ 接入不需要公网媒体服务器。

## 可选开源项目

- NapCatQQ: https://github.com/NapNeko/NapCatQQ
  - 常用的 QQ/OneBot v11 接入层。
  - 本项目的 `install-qq` 会下载 NapCatQQ 到 `vendor/napcat`。
- qbot: https://github.com/awfufu/qbot
  - 面向 NapCat 的 Go QQ Bot SDK。
  - 如果后续想把 QQ 接入层写成 Go 服务，可以考虑它。
- NcatBot: https://github.com/ncatbot/NcatBot
  - NapCat Python SDK。
  - 如果想在 Python 侧深度控制 NapCat，可以考虑它。

## 本项目如何对接

本项目提供：

```text
POST /webhook/onebot
```

OneBot 网关收到 QQ 消息后，把事件推到这个地址。项目会解析：

- 私聊：`private:<user_id>`
- 群聊：`group:<group_id>`
- 文本：`raw_message`

然后调用大模型，并优先通过 OneBot API 主动发送：

```text
send_private_msg
send_group_msg
```

如果主动发送失败，才回退到 OneBot quick operation 响应。

## 推荐配置步骤

1. 安装：

```powershell
python -m app.cli install
```

2. 首次配置：

```powershell
python -m app.cli init
```

3. 启动 NapCatQQ 并扫码：

```powershell
python -m app.cli qq-login
```

4. 登录成功后配置 OneBot HTTP：

```powershell
python -m app.cli configure-napcat
```

5. 重启 NapCatQQ，再启动本项目：

```powershell
python -m app.cli run
```

## 环境变量

```dotenv
ONEBOT_ACCESS_TOKEN=
ONEBOT_API_BASE=http://127.0.0.1:5700
ONEBOT_GROUP_REPLY_MODE=mention
QQ_LOGIN_COMMAND=
NAPCAT_DIR=vendor/napcat
```

如果配置了 `ONEBOT_ACCESS_TOKEN`，NapCat 和本项目两边需要保持一致。

`ONEBOT_GROUP_REPLY_MODE` 可设为 `mention`、`all` 或 `off`。默认 `mention`，群聊只有明确 @ 当前机器人时才处理；私聊始终正常回复。

## 常见问题

- `QQ_LOGIN_COMMAND is empty`：先运行 `python -m app.cli install-qq`，再运行 `python -m app.cli init`。
- `Cannot find module index.js`：不要在项目根目录直接运行 `node.exe ./index.js`，用 `python -m app.cli qq-login`。
- 浏览器访问 `/webhook/onebot`：只能说明服务是否响应，不能代表 QQ 消息测试成功。
- 能收到但不回复：先跑 `python -m app.cli test-llm`，再看日志是否出现 `OneBot active send ok`。

## 注意

这条路线是开源生态常用玩法，但仍要留意 QQ 平台规则、账号风控和隐私合规。生产使用建议增加管理员白名单、群聊开关、敏感内容过滤和审计日志。
