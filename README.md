# Tone Craft Skill · 吉他音色 AI 扒音色与真机精调

一套面向吉他手与 AI Coding Agent（Claude Code / Codex / Cursor / Antigravity 等）的**通用吉他音色复刻 Skill**。

它把“听原曲扒音色”拆成三个解耦层次：

1. **通用分析层（设备无关）**：对任意参考音频做频谱、动态、过载、立体声与延迟/混响定量分析（支持可选 6 声部分离），结合乐手设备考证，生成与具体效果器解耦的标准 `Tone Spec`。
2. **平台搭建层（多平台适配）**：
   - **Quad Cortex 真机直写**配合开源 [`qc-mcp`](https://github.com/lexasoft123/qc-mcp)，在核实的空白槽位里搭信号链，按脚踏布局配 Scene，逐项回读并标明未验证项。
   - **其他软效 / 真实单块**：输出带明确单位、替代方案和听感校准步骤的完整手工搭建参数卡，不伪造未经验证的预设文件。
3. **按需环境排查层（防过期设计）**：仅在连接异常时触发，先查当前版本与症状再给诊断，不盲套历史补丁。

> **为什么需要它，而不是只装 `qc-mcp`？**
> `qc-mcp` 提供设备读写和表头。`tone-craft-skill` 指导 AI 分析参考音频、核实写入位置、校准箱体话筒电平、检查并联干声和输入噪声门，再按你的实弹反馈精调。

---

## 一、快速安装

### 1. 安装本 Skill

把本仓库克隆到你的 AI 客户端对应的 skills 目录（以下任选其一）：

```bash
# 项目级（通用 .agents/skills 规范）
git clone https://github.com/pick3t/tone-craft-skill.git .agents/skills/tone-craft-skill

# Claude Code 用户级
git clone https://github.com/pick3t/tone-craft-skill.git "$HOME/.claude/skills/tone-craft-skill"

# Codex 用户级
git clone https://github.com/pick3t/tone-craft-skill.git "$HOME/.codex/skills/tone-craft-skill"
```

### 2. 安装基础音频分析依赖

需要 **Python 3.10+** 和 **FFmpeg**（含 `ffprobe`），建议在独立虚拟环境中安装：

```bash
cd tone-craft-skill
python3 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

> **可选增强（6 声部分离提取纯吉他轨）**：如需自动剥离鼓、贝斯、键盘，可在独立环境按 [requirements-separation.txt](requirements-separation.txt) 安装；**不装也能正常使用**，脚本会自动降级为原混音 + M/S 立体声分析。

---

## 二、可选项：连接 Quad Cortex 真机（`qc-mcp`）

如果你只是想扒音色、生成给其他软效或单块用的参数表，**直接跳过本节**即可。

如果你想让 AI **直接在你的 Quad Cortex 上放块、连线、拧旋钮**：

### 动手前必做 3 件事（安全第一）
1. 确认你的 Quad Cortex 固件版本在 **`qc-mcp` 支持范围（CorOS 4.0 / 4.1 / 4.2）** 内；
2. 先用官方 **Cortex Control** 或 **Cortex Cloud** 做一次**整机完整备份（Backup）**；
3. 新建时手动选一个**全新的空白预设槽位**（例如 `3B`）。精调时留在要调整的预设。

### 接入方式（二选一）
- **方式 A（推荐 · 图形化一键安装）**：前往开源项目 [lexasoft123/qc-mcp Releases](https://github.com/lexasoft123/qc-mcp/releases) 下载对应系统（macOS / Windows）的 **Patchbay** 安装并打开。它会自动部署 `qc-mcp` 并注册进主流 AI 客户端，支持与 Cortex Control 同屏运行的 Bridge 模式。
- **方式 B（直接让 AI 帮你装和配置）**：把下面「提示词 0」直接发给你的 Agent。

> Windows 上的 Patchbay 0.6.0 或 0.6.1 若卡在 `Starting daemon`，可把版本和脱敏报错交给 AI 只读排查。超时原因有多种，[v0.7.0 发布说明](https://github.com/lexasoft123/qc-mcp/releases/tag/v0.7.0) 已列出进程识别问题的修复。

### 构建前须知：QC 四种运行模式在搭建上的区别

搭建预设前，AI 会先只读检查并**提醒你当前的运行模式**（绝不擅自改你的全局模式）。虽然任意模式下 QC 都能通过屏幕下拉菜单选场景，但不同模式的脚钉分工不同，AI 为你设计的预设结构也会随之调整：

| 运行模式 | 脚钉 A–H 的作用 | AI 构建预设时的核心区别 |
|---|---|---|
| **Preset 模式** | 8 个脚钉都用来切不同预设 | 仍可写入多场景，但停在该模式时无法脚踩换段（需触摸屏切或切去 Scene/Hybrid）；AI 会重点设好默认起弹场景，并提醒你当前模式。 |
| **Scene 模式** | 8 个脚钉全部切场景（A–H） | 最多直接安排 **8 个独立段落场景**，不需要做上下排镜像；重点优化段落切换的箱头增益、湿声比例与等响平衡。 |
| **Stomp 模式** | 8 个脚钉全部做单块开关 | 改为「**核心基础音色 + 最多 8 个可自由组合开关的单块**」（如推子、八度、Boost、延迟、混响），重点做好脚钉映射与开关前后音量均衡。 |
| **Hybrid 模式** | 上排 A–D 与下排 E–H 各担一种模式（常见 Scene + Stomp） | 先确认哪排是 Scene、哪排是 Stomp（或 Preset）：把常用单块绑到 Stomp 排并避免和场景冲突；把 4 个主段落放进 Scene 排（需要时做 A/E、B/F、C/G、D/H 镜像）。若含 Preset 排会提醒踩该排会切走预设。 |

> **小建议**：一首歌既要切段落（如节奏 / 主题 / Solo）又想临时单踩推子、Boost 或八度，最顺手的是 **Hybrid（Scene + Stomp）**；纯按段落一键切换选 **Scene**；习惯像传统效果器盘一样逐个踩单块选 **Stomp**。

---

## 三、开箱即用提示词模板（直接复制）

### 提示词 0（可选）：让 AI 帮我安装并接入 `qc-mcp`

> 请帮我在本机安装并配置 Quad Cortex 的 MCP 服务（开源项目 `https://github.com/lexasoft123/qc-mcp`），并注册到我当前使用的 AI 客户端里。
> 要求：
> 1. 先检查我的系统环境（Windows / macOS / WSL2）、Python 版本和 Cortex Control 安装情况，再推荐最稳的接入方式（Patchbay 或命令行）；
> 2. 全程**只做只读连通测试**，严禁写入、切换或修改我 Quad Cortex 上的任何预设和全局设置；
> 3. 如果启动 daemon 或连接遇到报错，请按 `tone-craft-skill` 的排查流程只读定位原因，不要盲目修改系统或重装驱动。

---

### 提示词 1（连 QC 前推荐先跑一次）：只读安全连通测试

> 请使用 `qc-mcp` 只读连接我的 Quad Cortex，读取当前固件版本、运行模式以及我当前所在的槽位信息，确认该槽位是否为完全空白预设。
> **这一步仅做只读核验，严禁写入任何效果块、严禁切槽、严禁修改全局设置。**

---

### 提示词 2（核心场景）：听参考音频，直接往 QC 空白槽位搭预设

> 请使用 `tone-craft-skill` 帮我复刻这首歌的吉他音色：
> - **参考音频路径**：`./song.wav`（替换为你的实际音频路径，建议无损 WAV / FLAC 或高码率 MP3，只读使用）
> - **目标段落**：`0:15` 到 `0:40` 的主奏吉他（如有清音伴奏 / Solo 高潮段落也可写明时间）
> - **我的设备与监听**：【例如：双线圈电吉他琴颈拾音器 / 单线圈】，通过【监听音箱 / 耳机 / USB 声卡 / 真实吉他箱体 Return】监听
> - **目标槽位**：我已经在 Quad Cortex 上手动切到了 **空白槽位 3B**
>
> 请先做音频定量分析与乐手设备考证。写入前必须先核实当前确为 **空白槽位 3B**，再通过 `qc-mcp` 搭建完整信号链、配好 Scene 并回读保存。**严禁切槽、严禁碰其他预设、严禁改全局设置**。提高电平前请先提醒我把监听音量拧小。

---

### 提示词 3（不连 QC / 其他软效 / 真实单块）：生成通用音色方案与旋钮表

> 请使用 `tone-craft-skill` 分析 `./song.wav`（`0:15–0:40` 主奏吉他）的音色特征，并结合原乐手录音设备考证，输出一份标准音色方案与可直接照拧的参数表。
> 我的目标平台是：【例如：Line 6 Helix / Neural DSP 插件名 / 真实音箱 + 单块】，使用【双线圈/单线圈吉他】接【耳机/监听音箱/真实箱体】。

---

### 提示词 4（实弹精调闭环）：插琴试弹后用大白话继续调

> 我刚在 **3B** 槽位插琴试弹了一下，听感反馈如下：
> - 【例如：整体音量还是偏小】
> - 【例如：混响和延时不够给力，听着偏干】
> - 【例如：过载饱和度还不够爽，扫拨/连奏不够顺滑】
> - 【例如：不弹琴时底噪稍微有点大】
>
> 请按 `tone-craft-skill` 的试弹闭环流程，**先核实当前仍在 3B**，每次聚焦主要变量帮我实时精调、回读确认并保存回 3B，同时告诉我改了哪几个关键旋钮。

---

### 提示词 5 · 监听修正模式（边弹边调）

觉得声音太轻或底噪太大，留在要调的预设，把下面这句话复制给 AI。等它提示再弹。

> 请用 `tone-craft-skill` 进入监听校准，先核对当前预设，再告诉我怎么弹，看着实时表头帮我调响度和底噪，只改这个预设，复测通过后保存回原槽并核对。

AI 会请你正常弹、用力拨几下，再捂住琴弦。它看电平，你反馈听感。设备没有可用表头时，改用一分钟试弹或录音对比。

---

## 四、内置安全护栏

- **原音频只读**：绝不修改或移动你的原始曲目文件；
- **写前双锁核验**：每次写硬件或保存前必验当前槽位位置与状态（新建必须确认 4 行 0 块空白，精调必须确认仍在目标槽位）；
- **零全局副作用**：不擅自切槽、不覆盖他人预设、不改 Global EQ / I/O / 全局运行模式；
- **分级验收（L1–L5）**：严格区分规格完整（L1）、参数合法（L2）、真机回读（L3）、实测信号（L4）与人耳满意（L5），不虚报结果；
- **安全清场**：临时分析文件隔离在 `.tone-work/`，仅在用户确认验收后按任务清单经 `gio trash` 移入回收站，绝不误删原件。

---

## 五、目录结构与本地自检

```text
tone-craft-skill/
├── SKILL.md                       # Agent 核心入口规范
├── README.md                      # 人类阅读的上手指南与提示词模板
├── requirements.txt               # 核心分析依赖（numpy / scipy）
├── requirements-separation.txt    # 可选 6 声部分离依赖
├── references/
│   ├── analysis/                  # 通用声学测量、分轨反证与乐手设备考证
│   ├── tone-spec.schema.json      # 设备无关的 Tone Spec JSON Schema
│   ├── audition.md                # 监听修正、1 分钟试弹与 L1-L5 验收
│   ├── adapters/                  # 平台适配契约、Quad Cortex 适配器、通用手工指南
│   └── troubleshooting/           # 带版本前置校验的按需环境排错
├── scripts/
│   ├── analyze_tone.py            # 通用音频定量分析脚本
│   ├── validate_spec.py           # Tone Spec 校验与脱敏隐私扫描
│   └── finalize.py                # 验收后按清单安全清理临时文件
└── tests/                         # 全离线合成音频与模拟夹具回归测试
```

运行离线自检（不连接任何硬件）：

```bash
python3 -B -m unittest discover -s tests -v
python3 -B scripts/validate_spec.py --scan-tree .
```
