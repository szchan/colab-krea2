# Colab Krea 2 日漫生图工具箱 & Agent Skill (`krea2-anime`)

基于本地已登录的 `google-colab-cli`（`colab`），在 Google Colab GPU 上运行 **ComfyUI + Krea 2 Turbo + HDR VAE + 精选厚涂光影日漫 LoRA 生态 + 官方 Style Reference 仿画风**，同时打包为跨 Agent 通用 Skill（[`krea2-anime`](skills/krea2-anime/SKILL.md)）。

## 核心特性

1. **默认「即用即毁」单条命令出图（防 Colab GPU 忘关空转）：**
   执行 `./krea2.py gen ...` 默认自动申请临时 GPU（`krea2-ep-*`）、**仅按需下载本次用到的模型与 LoRA**、渲染全部图片、下载 PNG 到本地后，无论成功、失败还是超时中断，均通过 `try / finally` 强制停机释放算力，彻底告别忘跑 `stop` 扣费。
2. **五重防泄漏保护：**
   - **Pre-flight 预检**：建机前先校验参数、参考图存在性与 `colab` 登录态，参数错误零算力消耗。
   - **信号捕获与严格 `finally`**：捕获 `SIGINT`/`SIGTERM`/`SIGHUP` 后立即终止子进程并屏蔽二次中断，确保先完成停机。
   - **双重硬超时**：`colab exec --timeout 180` 防静默假死 + `--max-runtime`（默认 `900s`）本地总运行时钟兜底。
   - **3 次重试停机 + 服务器核验**：调用 `colab stop` 后复查 `colab sessions` 确认会话消失，并在输出末尾打印 `KREA2_OUTPUT_JSON=...`（含 `"vm_terminated": true`）。
   - **远端死人开关 + 人工兜底清扫**：远端守护进程在 `max_runtime + 120s` 到期后主动终止 ComfyUI 并尝试 `runtime.unassign()`；本地亦提供 `./krea2.py cleanup` 一键清扫残留实例。
3. **多条 Prompt 合并批量生图**：支持一次传入多条英文提示词或 `-n <batch>`，共用同一次冷启动与权重加载，省时省算力。
4. **ComfyUI 网页节点界面（可选常驻模式）**：仍保留 `./krea2.py up` + `--reuse` + `./krea2.py stop`，满足需要打开 Cloudflare 网页工作流交互调参的场景。

---

## 一、环境准备与安装

1. **本地环境**：Python `3.10+`，已配置 Google Colab 算力账号（Pro / Compute Units，支持 L4 或 A100 GPU）。
2. **安装并登录 `google-colab-cli`**：
   ```bash
   uv tool install google-colab-cli
   # 确认已登录且可连通 Colab
   colab sessions
   ```
3. **克隆本仓库**：
   ```bash
   git clone https://github.com/szchan/colab-krea2.git
   cd colab-krea2
   ```

---

## 二、快速上手（默认自动拉起与释放 GPU）

### 1. 直接文生图（默认 `--gpu L4` FP8 + `HDR VAE` + `masterpiece` 预设）

```bash
./krea2.py gen "Masterpiece painterly anime illustration, dramatic high-angle wide shot of a Japanese shrine maiden girl with long dark hair fluttering in the sea breeze and red ribbons leaning over the hood of a glossy deep blue sports coupe on a coastal highway at sunset, holding a cold silver soda can with glistening condensation droplets, blinding golden sunset sun flare reflecting off the metallic car paint and sparkling ocean waves, sharp dappled shadows across her face illuminating her glowing amber eyes, ultra-detailed translucent backlit hair strands, cinematic chiaroscuro lighting, rich brushwork, crisp dark ink outlines" --style masterpiece --aspect 16:9
```

### 2. 单次连出多张（共用一次 GPU 冷启动）

```bash
./krea2.py gen \
  "Prompt 1..." \
  "Prompt 2..." \
  --style chiaroscuro --aspect 16:9 -o ./outputs
```

### 3. 参考图仿画风（`--ref`，支持 1~3 张参考图）

```bash
./krea2.py gen "Dramatic wide-angle painterly anime illustration of a silver-haired girl on a rain-slicked Tokyo rooftop at golden twilight" --ref path/to/ref_art.jpg --aspect 16:9
```

### 4. 切到 A100 全精度 BF16

```bash
./krea2.py gen "..." --gpu A100 --aspect 16:9
```

### 5. 异常兜底清扫

```bash
./krea2.py cleanup
```

---

## 三、Agent Skill 接入说明

标准 Skill 目录位于 [skills/krea2-anime/](skills/krea2-anime/SKILL.md)。由于部分 Agent 沙盒会阻断跨出技能目录的软链接访问，仓库提供 [scripts/install-skill.sh](scripts/install-skill.sh) 将 Skill **以实体文件副本**安装到 `~/.agents/skills`、`~/.gemini/config/skills` 和 `~/.claude/skills`（`git pull` 更新后重新运行一次即可同步）：

```bash
git clone https://github.com/szchan/colab-krea2.git
cd colab-krea2

# 一键复制实体文件到全局 Agent 技能目录（非软链接，沙盒安全）
./scripts/install-skill.sh

# 如只需安装到指定目录，可手动复制或传 --target：
# ./scripts/install-skill.sh --target ~/.gemini/config/skills
# 或直接 cp -R skills/krea2-anime ~/.agents/skills/krea2-anime
```

Agent 触发该 Skill 时会自动遵循：
- 仅使用默认的临时自清理模式（禁止调用常驻 `up`）；
- 多图合并单次调用减少冷启动；
- 校验输出 `KREA2_OUTPUT_JSON` 中 `"vm_terminated": true`，异常时立即执行 `cleanup` 并复查 `colab sessions`。

---

## 四、可选：常驻 ComfyUI 网页交互模式

如果你需要打开浏览器操作节点界面：

```bash
# 1. 启动常驻 VM、全量下载工作流依赖并暴露 Cloudflare 公网隧道
./krea2.py up --gpu L4

# 2. 复用该常驻会话（隧道健康时直连 HTTP API，不走易阻塞的 Colab 内核）
./krea2.py gen --reuse "Masterpiece painterly anime illustration..." --aspect 16:9

# 3. 用完务必手动释放算力
./krea2.py stop
./krea2.py status
```

网页内置 4 套预置工作流（在 ComfyUI 左侧 **Workflows** 打开）：
- `krea2_anime_fp8.json` / `krea2_anime_bf16.json`：厚涂光影文生图（串好 `ricecake r128 + NSSv3 + Afterlight + Detailer + HDR VAE`，并预留一键开启 `ZaeY_UltraQuality_Krea2`）
- `krea2_style_ref_fp8.json` / `krea2_style_ref_bf16.json`：官方 Style Reference 仿画风工作流

---

## 五、内置 10 种日漫风格预设（`./krea2.py styles`）

| 预设 (`--style`) | 默认步数 | 说明 | 核心 LoRA 栈 | 自动触发词 |
| :--- | :--- | :--- | :--- | :--- |
| `masterpiece`（默认） | 10 | 社媒爆款精致厚涂光影日漫 | `r128@0.75` + `NSSv3@0.75` + `Afterlight@0.45` + `Detailer@0.55` | 无 |
| `chiaroscuro` | 10 | 极致明暗逆光厚涂 / 斑驳面部光影 | `r128@0.65` + `ZaeyUltra@0.70` + `z3zz4@0.45` + `Detailer@0.55` | `@ZMSTYL3` |
| `mrpopo` | 10 | Mrpopo 动画电影光影与色彩强化 | `r128@0.55` + `mrpopo_anime_v3@0.85` + `masterpieces@0.50` | `masterpiece, very aesthetic` |
| `z3zz4` | 10 | 华丽日系角色立绘厚涂与微细节 | `r128@0.50` + `z3zz4@0.85` + `AddMicroDetails@0.45` | `addmicrodetails` |
| `anime` | 8 | 纯净精调日漫插画 | `r128@1.0` + `Detailer@0.40` | 无 |
| `luminous` | 8 | 电影级发光日漫 / 新海诚光影 | `r128@0.80` + `luminous-anime-film@0.85` + `Afterlight@0.35` | `luminous anime film style` |
| `cel` | 8 | 经典平涂赛璐璐日漫 | `r128@0.85` + `flat-cel-anime@0.90` | `flat cel anime style` |
| `opensky` | 8 | 晴空通透 / 治愈夏日天空 | `r128@0.80` + `open-sky-anime@0.95` | `open sky anime style` |
| `retro` | 8 | Krea 官方 90 年代复古紫色调日漫 | `krea2_retroanime@1.0` | `purple retro anime style` |
| `base` | 8 | 纯 Krea 2 Turbo 原生底模 | 无 | 无 |

常用微调参数：
- `--vae hdr|standard`：默认 `hdr`（`qwen_image_HDR_vae_fp32_comfy.safetensors`）；可选 `standard`（`qwen_image_vae.safetensors`）
- `--detailer 0.6`（或 `0` 关闭）：调节 `Detailer-KREA2` 发丝微细节强度
- `--anime-strength 0.7`：调节基础日漫 LoRA 权重
- `--max-runtime 900`：临时模式硬超时秒数（超时自动停机）
- `--aspect`：`1:1` / `3:4` / `4:3` / `2:3` / `3:2` / `9:16` / `16:9`（或 `--size WxH`）

---

## 六、目录结构

```text
.
├── LICENSE                           # MIT 开源协议
├── scripts/
│   └── install-skill.sh              # 将 Skill 以实体文件安装到全局 Agent 技能目录
├── skills/
│   └── krea2-anime/                  # 标准跨 Agent Skill 包（唯一源码源）
│       ├── SKILL.md                  # Agent 触发说明与防泄漏工作流规范
│       ├── references/
│       │   └── styles-and-prompts.md # 10 套风格预设与高对比厚涂提示词配方
│       └── scripts/
│           ├── krea2.py              # CLI 主程序（默认即用即毁 + cleanup）
│           ├── setup_comfyui.py      # 远端初始化（支持按需下载 + Watchdog）
│           └── run_prompt.py         # 远端 ComfyUI 单次/批量提交器
├── krea2.py                          # -> skills/krea2-anime/scripts/krea2.py 软链接
├── remote/
│   ├── setup_comfyui.py              # -> ../skills/krea2-anime/scripts/setup_comfyui.py
│   └── run_prompt.py                 # -> ../skills/krea2-anime/scripts/run_prompt.py
├── workflows/                        # ComfyUI Web UI 预置工作流 (fp8 / bf16)
├── README.md
└── outputs/                          # 本地自动下载保存的 PNG 成图（已加入 .gitignore）
```

---

## 七、开源协议与版权声明

- 本仓库中的脚本、ComfyUI 工作流 JSON 与文档基于 [MIT License](LICENSE) 开源。
- 运行时按需下载的 Krea 2 底模、文本编码器、HDR VAE 及社区日漫 LoRA 权重分别遵循各自上游模型作者的开源或使用许可协议。
