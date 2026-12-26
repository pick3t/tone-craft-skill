---
name: tone-craft-skill
description: >-
  Analyze guitar tones from reference recordings, design a portable Tone Spec, map it to a rig,
  and refine settings from playing feedback. 用于扒吉他音色、单曲吉他分轨与声学测量、仿乐手音色、
  Quad Cortex 预设搭建、真实单块及软件效果器手工参数表、监听修正（边弹边看表头调响度和底噪）、湿度和过载精调、连接排查。
  For transcription, score editing, or fretboard lessons, use a score or teaching workflow.
---

# Tone Craft · 吉他音色复刻

先交代目标段落、要听的声音和最值得试的动作。只加载命中任务的资料。
已有分析可直接搭建，已有预设可直接试弹修正。纯分析、文件导出和排错不隐含硬件写入授权。

## 按需路线

| 需求 | 必读内容 | 返回结果 |
|---|---|---|
| 从音频扒音色 | [声学测量](references/analysis/acoustic-analysis.md)、[Tone Spec](references/tone-spec.schema.json) | 分段证据、听感目标、疑点 |
| 需要分轨或估计不稳 | [分离与反证](references/analysis/separation.md) | 分析域、串音和残差说明 |
| 要求考证原设备 | [设备考证](references/analysis/gear-research.md) | 可追溯资料与适用年代 |
| 将音色落到平台 | [适配契约](references/adapters/adapter-contract.md)，再选下方一个适配器 | 实现计划、差异与上限 |
| 真机 QC | [Quad Cortex](references/adapters/quad-cortex.md) | 授权范围内的搭建与回读 |
| 单块、未知插件或缺接口 | [手工搭建](references/adapters/manual.md) | 带单位的旋钮表与替代方案 |
| 插琴反馈 | [试弹验收](references/audition.md) | 最小改动、等响复测、修订号 |
| 监听修正 / 实时表头校准（「进入监听校准」「看着我的演奏调响度和底噪」） | [监听修正](references/audition.md)，QC 加读[表头边界](references/adapters/quad-cortex.md) | 分段实测与前后对比，缺表头改用试弹或录音 |
| 遇到连接异常 | [诊断索引](references/troubleshooting/index.md) | 只读复现、版本适用性、停止条件 |

## 1 · 分析

- 原件只读。确认录音版本、目标角色与时间段。用户已给目标时沿用，缺失时先标明所选片段。
- 以原混音作基准，独立吉他输入用 `--isolated`。六轨结果始终标为估计。辨不清两把吉他时记录歧义。
- 无需分离可用 `--separation off`。自动模式仅用可信本地模型，缺失时保留混音和立体声分析。
- 每个区段使用独立 ID。音色规格记录证据与目标，Rig Profile 记录监听和输入，Player Profile 记录偏好。
- 区分录音事实、设备资料、测量、推断、复刻选择和用户偏好。未知量用 null，置信度为零。
- 保留相对音量、尾音、声像、过载动态的优先级。模型编号、端口和旋钮值放平台计划。
- 核验多个片段后再决定场景，不能由单个自相关峰、谐波比或频谱分位直接确定效果器参数。

在 Skill 根目录运行。时间单位秒，也可用分秒格式，终点不含。脚本拒绝覆盖已有输出。

```sh
python3 -B scripts/analyze_tone.py reference.wav --start 12 --end 29 --role lead -o Song.tone.json
python3 -B scripts/validate_spec.py Song.tone.json
```

脚本生成一个待审片段。人工核听后补足场景意图、参考乐句和验收标准。多段合并规则见声学测量。
纯咨询可只回复听感，按用户要求交付文件。回报测量域、近似项和无法验证的项目。

## 2 · 搭建与试弹

1. 先确认拾音器、输入、监听终点和单/双声道。缺信息则给明确标注假设的手工方案。
2. 核对型号、软件版本、实际模型库与能力，再选硬件写入、已验证格式导出或手工指南。
3. 先搭单一干声通路，检查增益与输出，再加湿声并等响比较。成品应能听到目标过载与回声。
4. 先把监听音量收低。反馈太轻或底噪大时主动提示可说「进入监听校准」。先查通路、输入门和各级衰减。
5. 每轮只动一到两个主要变量。回读当前值再改，保留用户手调。记下实际差异和复测乐句。
6. 音色目标变更递增 spec_revision。实际搭建递增 build_revision 并绑定当前规格。
   每次改动清空过期回读。新回读验证后将 readback_revision 设为对应 build_revision。

### 硬件边界

- 限用户明确授权的当前设备、目录、位置及动作。建新预设须证实槽位空白，更新须确认原对象与覆盖权限。
- 写前和保存前分别核验目标身份、编辑状态和预期差异。身份不明、并发变化、锁拒绝、超时均停止写入。
- 不切槽、不调用整机恢复、不改全局设置、不处理其他预设。严禁用清空、重载或盲目重试模拟回滚。
- 同一设备写入串行，批次间检查前置状态及回读。失败时说明已落地部分、未保存状态和最小恢复步骤。
- 不宣称文件可导入或真机已保存，除非相应验证实际完成。读不到某项就列为未验证。

## 3 · 异常排查

只在出现对应症状时读诊断索引，再按环境与版本加载单条记录。未复现、版本未知或已修复就退出该路径。
历史补丁仅供定位。无接口时继续提供可完成的分析与手工方案，禁止自行改配置或重启服务。

## 验收等级与交付

- L1 规格及证据可追溯，已核听目标段。L2 平台计划通过参数、连线和资源检查。
- L3 真机回读或目标软件实际导入。L4 同源 DI 或实弹信号复测。L5 用户明确认可。
- 分项列实测和缺口，只报连续通过的等级。手工方案可单独记录试弹反馈，不跳过缺失的检查。
- v1 标准文件交付只含 `Song.tone.json`、`Song_tone.md`，有真实回读时加脱敏的 `Song_readback.json`。
  分析摘要、旋钮表、校准、试弹、分歧与验收放入同一份指南。未经验证的原生格式不进白名单。
- 区分任务目录与技能仓。临时音频、估计轨和缓存只放任务的 `.tone-work/`，原件、共享依赖与最终件分开。
- 仅登记本次新建且已逐一确认的临时文件。清单放在任务目录外，有回读的三步均附加 `--readback`。

```sh
python3 -B scripts/finalize.py Song.tone.json --manifest ../job.json --record .tone-work/guitar.wav
python3 -B scripts/finalize.py Song.tone.json --manifest ../job.json --dry-run
```

用户确认验收后才将最后的 `--dry-run` 改为 `--apply --accepted`。只走 gio trash，缺工具时保留文件。
不按白名单取反删除。未登记的文件、链接、目录、改动过的文件和原始音频均不得移动。

## 依赖与维护

- Python 3.10+、FFmpeg/ffprobe、[核心依赖](requirements.txt)。在隔离环境安装，CPU 可用。
- [可选六轨依赖](requirements-separation.txt) 独立安装。仅真机模式需要目标平台已授权的 MCP/SDK。
- 校验用 `python3 -B -m unittest discover -s tests -v`、skill-creator 的 quick_validate.py、
  `python3 -B scripts/validate_spec.py --scan-tree .`。只用合成夹具，默认离线，不连硬件。
- 维护本 Skill 自身源码时，本地修改验证通过后在其独立 main 分支 commit 并 push 同步远端仓库。
  同步前复核 origin、暂存差异与脱敏扫描，仅提交审过的通用源码、测试和文档。同步后对比远端 main 与 HEAD。
  禁止提交音频、模型、预设清单、用户资料、路径、设备标识和凭据。权限异常或冲突保留本地，禁止强推。
- 普通扒音色与调音任务不修改或发布技能仓。
