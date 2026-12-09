# 不坑盒子 AI 中转 + 一键补丁

给「不坑盒子（BKOffice）」Word 插件用的本地 AI 中转与补丁工具集。仅用于自己购买的软件与自己的 API Key。

## 组成

| 组件 | 作用 |
|---|---|
| BukengRelay.exe | 本地 AI 中转（图形配置 + 后台常驻服务），把插件写死的 AI 地址转到任意 OpenAI 兼容上游 |
| BukengPatcher.exe | 一键打补丁：校验基线 → 打 IL 补丁（VIP 门面 + 深层权限 + 原生 Bearer）→ 可选设置客户端限时秒数 → 自动备份 |

## 快速开始

1. 设置环境变量（密钥不要写进仓库/配置文件）：

```powershell
setx BUKENG_AI_KEY "sk-你的key"
setx BUKENG_AI_BASE "https://api.deepseek.com/v1"
setx BUKENG_AI_MODEL "deepseek-flash"
```

2. 关掉 Word / BKOffice，运行 BukengPatcher.exe，点「一键打补丁」（会先备份 Library.dll.bak）。
3. 打开 BukengRelay.exe，确认上游/模型 →「测试连接」→「保存配置」→「开启中转（后台）」。
4. 重开 Word，插件 AI 功能即走你的上游。

## 配置优先级

环境变量（BUKENG_AI_KEY / BUKENG_AI_BASE / BUKENG_AI_MODEL）> 配置文件 ai_relay.config.json。

配置保存在 exe 同目录，按 mtime 热加载：改完保存即生效，无需重启。

## 客户端限时

插件 AI 弹窗底部的「限时」进度条走的是客户端自己的 120 秒请求超时（Library.Auth2026.Auth2026AIClient）。
BukengPatcher.exe 里可直接填秒数（10–86400）改写该常量，例如 600 = 10 分钟。

## 版本兼容

补丁锚点只对 profiles/ 中记录的基线 sha256 有效（当前 2026.12.08）。
客户端按日期目录自动更新后 Library.dll 会被整体替换，补丁器会因基线校验失败而拒绝写入——这是有意的保护。

## 构建

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

需要 Python 3.10+ 与 PyInstaller。

## 免责

本项目仅做本地二进制修补与流量转发，不包含任何服务端绕过；请在有合法授权的软件副本与 API 账户上使用。
