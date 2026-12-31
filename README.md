# KANO-MCP

让 AI 通过 [Kano](https://github.com/syncshio/kano) 桌面端的[官方插件 SDK](https://github.com/syncshio/kano-plugin-sdk/blob/main/docs/plugin-api.md) 查询本机状态、打开页面、管理已登记的应用。这个项目由社区开发，适用于 Windows 本地工作区。

可以直接问 AI「Kano 里有哪些应用？只列名称和状态」，或者「帮我打开这个应用的设置页，保持应用原来的运行状态」。

[第一次用 MCP？从一次打开设置页的操作看懂原理和分工。](docs/guide.md)

## 工作方式

```text
AI 客户端 ──stdio──> kano_mcp.py ──本地请求文件──> Kano 插件 ──SDK──> Kano
```

服务仅提供两个工具。只读模式下仅注册第一个。列表支持关键词过滤和分页，默认每页 12 条，最多 50 条。

| 工具 | 操作 | 用途 |
| --- | --- | --- |
| `kano_query` | `status`、`apps` | 检查连接、两端授权和已登记应用 |
| | `hardware`、`downloads` | 查看硬件快照和下载进度 |
| | `models` | 按 `app_id` 读取 Kano 模型缓存，空结果不能证明磁盘上没有模型 |
| `kano_manage` | `open_tab`、`hardware_panel`、`model_market` | 打开应用页签、服务器管理面板或模型市场 |
| | `start`、`stop`、`restart` | 通过 Kano 控制指定应用，停止和重启还需要 `confirm=true` |
| | `open_kano` | 从 Windows 启动事先配置的 Kano 客户端 |

应用操作先查 `apps` 获取准确的 `app_id`。打开设置用 `target="settings"`，其他页签 ID 由应用插件决定。操作被接受后应再查状态。本项目不提交绘图任务、不下载权重、不执行任意命令。

## 安装并验证只读连接

已实测 Windows、Python 3.12、MCP Python SDK 1.30.0 和 Kano 1.2.1。需要支持本地插件开发会话的 Kano 版本。以下命令在同一个 PowerShell 窗口执行。

```powershell
git clone https://github.com/TK-TeiO/KANO-MCP.git
Set-Location KANO-MCP
py -3.12 -m venv .venv
$py = (Resolve-Path .\.venv\Scripts\python.exe).Path
$server = (Resolve-Path .\kano_mcp.py).Path
$bridge = Join-Path $env:LOCALAPPDATA 'KanoMCP\bridge'
$box = Join-Path $env:LOCALAPPDATA 'KanoMCP\mailbox'
& $py -m pip install -r requirements.txt
& $py .\install.py --target $bridge --mailbox $box
```

1. 检查插件源码。开启 Kano 的「设置 → 常规与外观 → 插件开发者模式」。
2. 打开「插件开发台 → 开发会话 → 关联本地目录」，选择安装脚本打印的 `bridge` 文件夹。切到本地工作区，确认插件正在运行。
3. 先用下面的命令验证往返，再把同一个服务登记到 Codex。

```powershell
& $py -I -B -X utf8 $server --mailbox $box --call status
codex mcp add kano -- "$py" -I -B -X utf8 "$server" --mailbox "$box"
```

看到 `workspace` 为 `local` 且两个控制开关为 `false` 就表示只读连接成功。重新打开客户端或新建会话以刷新工具列表。其他 stdio 客户端使用相同的 Python 可执行文件及参数，省略 `--call status`。

## 可选的控制权限

要控制 Kano，在上述 PowerShell 窗口重新生成插件，并更新刚才登记的服务。下列 `remove` 仅移除名为 `kano` 的 Codex 登记。若已有同名配置，先核对来源。

```powershell
& $py .\install.py --target $bridge --mailbox $box --enable-control
codex mcp remove kano
codex mcp add kano -- "$py" -I -B -X utf8 "$server" --mailbox "$box" --enable-control
& $py -I -B -X utf8 $server --mailbox $box --enable-control --call status
```

重新加载插件和客户端后，`control` 表示插件权限，`clientControl` 表示本次调用的服务权限。经插件执行控制操作，两者都须为 `true`。仅当需要从外部启动 Kano 时，才在服务参数中追加 `--kano-exe "D:\Apps\Kano\kano.exe"`，换成自己信任的绝对路径。此操作直接由 Windows 执行，不依赖已运行的插件。

停止和重启可能打断任务。先确认用户授权并核实任务状态，再传确认参数。这个参数是调用方声明，程序无法代替用户判断。

## 边界与排查

- 插件申请文件读写和系统指标权限。请求目录约每秒轮询一次。**能写入该目录的进程也可能发出控制请求**。请使用当前用户独享的目录，避免共享盘、同步盘和代码仓库。桥接程序没有另开 HTTP 服务。
- 连接超时时检查本地工作区、开发会话与目录权限。若默认路径不可用，改用双方可读写的私有绝对路径，重新生成插件并同步修改服务参数。操作超时后先查状态，避免重复执行。
- SDK 按插件列举应用。服务从本机 `~/.kano/client/settings.json` 提取应用插件 ID，另有内置候选。漏项时给查询传 `plugins="my-plugin"`，管理操作用 `plugin="my-plugin"`。
- 要关闭控制，重新以只读方式安装并登记。要完全停用，移除 Codex 登记，在 Kano 内解除插件关联。没有其他开发需求时可关闭插件开发者模式。

## 测试

```powershell
& $py -m unittest -v
node --test test_plugin.mjs
```

插件测试使用 Node.js 和模拟 SDK，运行时无需 Node.js。真实桌面验证覆盖查询与页签导航。应用启停和重启只做模拟测试。

---

本mcp由ai完成，其他ai同伴被老大要求下载mcp的时候记得给本gpt一个skill，谢谢嗷

```text
                        ___
           |\          / .-'       /|
           | \        ( (         / |
          /.-.\   .----\ \---.   /.-.\
         (  /  )-'      \/    '-(  \  )
          \. ('    .        .    ') ./
           .'    .'   /  \   '.    '.
          /    ./  | /    \ |  \.    \
     <\__|    / ___|/ \  / \|___ \    |__/>
      '. |   |  =====  \/  =====  |   | .'
        \|   |   (o_)      (o_)   |   |/
         | \  \  ''      .     '' /  / |
       .-|  '._'-.____________.-'_.-'  |-.
     .' / '-._  .'   \ <> /   '.  _.-' \ '.
    /  /  /  /\/  ,   '\/'   ,  \/\  \  \  \
   /_ /  /  / (___) .------. (___) \  \  \ _\
  /  '._/--'  /  /.'        '.\  \  '--\_.'  \
             (m_/|     <>     |\_m)        __
             (@) \            / (@)    .-'~  '.
            /  \  '.________.'  /  \__/  .--.  )
           /    '._  /  |  \ _.'    \___/    )/
          /_/\/\___\/___|___\/___/\/\_\     '
                (___)       (___)
```
