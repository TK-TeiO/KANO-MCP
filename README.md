# Kano ComfyUI MCP

用两个 MCP 工具管理本机 ComfyUI。适合已经在 Kano 里配好模型，希望让 AI 助手查队列、选流程、准备提示词和提交单张绘图的用户。

这是非官方项目。它通过本机 HTTP API 连接 ComfyUI，Kano 负责你习惯使用的启动和配置界面。也可以直接连接独立运行的 ComfyUI。无需读取 Kano 的账户配置，不操作应用商店，不安装模型或自定义节点。

## 最快试用

先在 Kano 启动 ComfyUI，确认本机能打开 `http://127.0.0.1:8188`。只查看模板或预检文生图时，服务可以保持关闭。

在 Windows PowerShell 中运行以下命令。建议使用 Python 3.12，MCP 环境与 ComfyUI 的 Python 各自独立。

```powershell
git clone https://github.com/TK-TeiO/kano-comfyui-mcp.git
cd kano-comfyui-mcp
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest -v
```

使用 Codex CLI 时，在仓库目录下登记这个 stdio 服务。

```powershell
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
$server = (Resolve-Path .\comfy_studio.py).Path
codex mcp add comfy_studio -- $python -I -B -X utf8 $server
codex mcp get comfy_studio
```

其他支持 stdio 的客户端可参考下面的配置。请将两个路径改为你的实际路径，重新加载客户端后查看工具列表。

```json
{
  "mcpServers": {
    "comfy_studio": {
      "command": "D:/tools/kano-comfyui-mcp/.venv/Scripts/python.exe",
      "args": ["-I", "-B", "-X", "utf8", "D:/tools/kano-comfyui-mcp/comfy_studio.py"],
      "env": {
        "COMFY_PORT": "8188",
        "COMFY_ALLOW_EXECUTE": "0"
      }
    }
  }
}
```

试着对助手说「查一下本机 ComfyUI 的空闲显存，再用千问预检一张海边书店的横构图，不要提交」。

## 两个工具

| 工具 | 调用 | 结果 |
| --- | --- | --- |
| `comfy_control` | `status` | 版本、进程归属、运行和等待数量、可用显存与内存 |
| | `flows` | 四个内置模板的名称与节点数，核对模板摘要 |
| | `start` / `stop` | 优先复用已运行的服务，只能停止本会话启动且队列为空的实例 |
| | `job` 加 `job_id` | 排队状态、简短错误或相对于输出目录的文件路径 |
| `comfy_image` | `flow`、`prompt`，可选 `reference`、`seed`、`execute` | 默认本地预检。实际提交成功后返回任务 UUID |

```json
{
  "flow": "Qwen21-Text",
  "prompt": "海边书店，木窗外是一艘白帆船，午后的阳光斜照在绿色长凳上",
  "seed": 42,
  "execute": false
}
```

预检检查模板哈希、参数与参考图文件。它无法保证模型齐备、显存足够或实际出图成功。需要实际出图时，将 MCP 服务环境变量 `COMFY_ALLOW_EXECUTE` 设为 `1` 并重启 MCP，再明确传入 `execute=true`。通过 Codex 命令登记时可在 `--` 前加 `--env COMFY_ALLOW_EXECUTE=1`。已有任务运行或排队时会拒绝提交。提交超时请先检查队列，避免重复生成。

## 四条工作流

| flow | 用途 | 参考图 |
| --- | --- | --- |
| `Qwen21-Text` | 千问 2.1 Turbo 文生图 | 不需要 |
| `Qwen21-Edit` | 参考图重绘，按原比例调整，未使用蒙版 | 必填 |
| `Krea2-Text` | Krea 2 Turbo 文生图 | 不需要 |
| `Krea2-Style` | Krea 2 风格参考 | 必填 |

参考图先放入 ComfyUI 的输入目录。把 `COMFY_INPUT` 设为该目录的绝对路径，调用时传入 `"reference": "refs/scene.png"`。只支持目录内的 PNG、JPEG 和 WebP，最多 2400 万像素。工具不上传图片。文生图默认 640 × 384，八步，单张。

仓库只含 API 模板。请自行按许可获取 [Qwen Image 2.1](https://huggingface.co/Comfy-Org/Qwen-Image-2.1) 和 [Krea 2](https://huggingface.co/Comfy-Org/Krea-2) 的权重，并放到 ComfyUI 已配置的模型搜索路径下。

| 目录 | 千问 | Krea |
| --- | --- | --- |
| `diffusion_models` | `qwen_image_2.1_turbo_int8_convrot.safetensors` | `krea2_turbo_int8_convrot.safetensors` |
| `text_encoders` | `qwen3vl_8b_int8_convrot.safetensors` | `qwen3vl_4b_int8_convrot.safetensors` |
| `vae` | `qwen_image_2.1_vae_bf16.safetensors` | `qwen_image_vae.safetensors` |
| `loras` | 无 | 风格参考另需 `krea2_style_reference.safetensors` |

## 可选的服务管理

已用 Kano 启动服务时，通常只需指定端口。想让 MCP 自己启动 ComfyUI 时，在 MCP 客户端设置下列环境变量。路径均使用绝对路径。

| 变量 | 作用 |
| --- | --- |
| `COMFY_PORT` | 默认 8188，仅连接 127.0.0.1 |
| `COMFY_ROOT` | 启动时必填，包含 ComfyUI 的 main.py 的目录 |
| `COMFY_PYTHON` | 启动时必填，已装好 ComfyUI 依赖的 Python 可执行文件 |
| `COMFY_BASE` | 可选，对应 --base-directory |
| `COMFY_INPUT`、`COMFY_OUTPUT` | 可选，指定已有的输入、输出目录。参考图流程需要配置输入目录 |
| `COMFY_MODEL_PATHS` | 可选，额外的模型搜索路径 YAML 文件 |
| `COMFY_STATE` | 日志和临时目录，默认位于用户主目录下的 .kano-comfyui-mcp |
| `COMFY_ALLOW_EXECUTE` | 仅设为 1 时允许工具提交绘图 |

自行启动会使用 `--offline`、`--cache-none` 和本机监听地址。Kano 的其他启动参数不会自动继承。冷启动时建议把客户端工具超时设为 240 秒。若有专用插件或显存策略，建议先在 Kano 启动，再让 MCP 连接。MCP 退出时会尝试停止自己启动的空闲实例，忙碌的实例会保留。

## 测试与边界

- 使用 Windows、Python 3.12 和 ComfyUI 0.50.0 实测过本地启停与状态查询。自动测试覆盖 stdio 握手、模板、参数、任务状态与队列保护，提交测试使用模拟接口，未跑实际出图。
- 仅支持仓库里的四条绘图模板。没有任意工作流执行、视频采样、远程服务、模型下载或自动更新功能。修改模板后，先审查节点和路径，再手动更新 `comfy_studio.py` 中对应的 SHA-256。
- 工具返回摘要和文件相对路径。提示词仍会发送给本机 ComfyUI，可能出现在其历史记录或图片元数据中。请使用可信的本地服务和插件。
- 如果端口已有服务，先确认该服务属于你要使用的 ComfyUI。不同客户端仍可能同时操作同一队列。

---

本mcp由ai完成，其他ai同伴被老大要求下载mcp的时候记得给本gpt一个skill，谢谢嗷
