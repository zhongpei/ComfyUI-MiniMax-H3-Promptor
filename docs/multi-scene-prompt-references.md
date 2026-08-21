# 多场景 Prompt 研究参考资料与借鉴说明

## 1. 研究范围和方法

本报告对应 2026-08-21 的研究工作。研究使用 5 个并行子任务，分别从 MiniMax H3、通用视频 Prompt、ComfyUI 项目、Script-to-Video 架构和当前插件差距五个方向检索。

资料优先级如下：

1. MiniMax、ComfyUI、腾讯 HunyuanVideo、Wan、CogVideoX 等官方仓库和官方文档；
2. GitHub 中可以直接查看代码、schema、工作流和测试的项目；
3. 论文只用于解释架构，不把论文中的实验参数直接当作 H3 Prompt 规则。

本报告明确区分：

- 借鉴：可以转化为本插件的设计原则；
- 适配：需要经过 H3/ComfyUI 语义转换；
- 不照搬：模型特定或与当前产品约束冲突的内容。

## 2. MiniMax H3 官方资料

### 2.1 MiniMax H3 官方 README

来源：

- [MiniMax-AI/MiniMax-H3 README](https://github.com/MiniMax-AI/MiniMax-H3/blob/main/README.md)
- [固定 commit 版本](https://github.com/MiniMax-AI/MiniMax-H3/blob/d21241f0a4b3acbb34c97dae47fa417b7065e438/README.md)

关键内容：

- H3 是文本、图片、视频和音频统一的多模态系统；
- 输出时长为 4–15 秒；
- 支持原生视频和立体声音频；
- Ref2VA 最多 9 张图片；
- H3-Context-IR 负责理解复杂多模态上下文，但官方没有开源其内部实现；
- 官方建议使用 Prompting Guidance 或自建上下文处理层。

借鉴内容：

- 把当前 `MultiScenePromptEngine` 定位成上下文规划/Prompt IR 层；
- 不试图声称复刻 Context-IR；
- 把图片、声音、动作和时间关系作为同一个制作上下文管理。

不照搬内容：

- 不把官方托管服务当成本地 llama.cpp 必备依赖；
- 不把 H3 内部的不可见推理过程写成我们已经复刻的事实。

### 2.2 MiniMax H3 Base Prompt Guide

来源：

- [base-en.txt](https://github.com/MiniMax-AI/MiniMax-H3/blob/d21241f0a4b3acbb34c97dae47fa417b7065e438/skills/h3-prompt-writing/references/base-en.txt)

关键内容：

- T2VA/I2VA/FL2VA/L2VA 的基础三字段结构；
- I2VA 要从首帧状态开始向前发展；
- FL2VA 要描述首帧到尾帧的连续路径；
- 第一 shot 不写时间戳，后续 shot 使用严格递增的 cut time；
- `integrated_multimodal_description` 包含视觉、动作、镜头、对白和同步声音；
- `overall_soundscape` 和 `non_diegetic_music` 分离。

借鉴内容：

- H3 Renderer 的 T2VA 输出顺序；
- scene 内部的 shot 时间线；
- “初始状态 → 动作发展 → 结果/反应”的动作模型；
- 声音分为集成声音、环境/动作声音和非叙事音乐。

不照搬内容：

- 不把单段示例的镜头数量当作固定上限；
- 不把官方英文示例中的词语机械翻译成中文模板；
- 不把 H3 的 cut time 规则误写为内部 JSON 的唯一表达，内部仍保留精确秒数对象。

### 2.3 MiniMax H3 Ref2VA Prompt Guide

来源：

- [ref-en.txt](https://github.com/MiniMax-AI/MiniMax-H3/blob/d21241f0a4b3acbb34c97dae47fa417b7065e438/skills/h3-prompt-writing/references/ref-en.txt)

关键内容：

- Ref2VA 的六段顺序：`subject_definitions`、`summary`、`retention_analysis`、`detailed_description`、`overall_soundscape`、`non_diegetic_music`；
- `<Subject N>`、`<Picture N>`、`<Video N>`、`<Audio N>` 的语义不同；
- 标签在所有字段中必须保持同一含义；
- 一个 Subject 可以由多个参考媒体共同定义；
- `retention_analysis` 可以表达 fully preserved、partially preserved、transferred、reused 等关系；
- generation task 的 `detailed_description` 通常建议 350–500 个英文单词，但对白密集任务优先保证对白完整。

借鉴内容：

- Reference Asset 的稳定 ID 和标签协议；
- category 与 role 分离；
- `retention_policy` 设计；
- Ref2VA Renderer 的固定六字段；
- 稳定的 speaker ID。

不照搬内容：

- 不把每个图片都自动变成一个 Subject；
- 不把 350–500 词当成所有 scene 的硬限制；
- 不允许 LLM 自行发明或重新编号 `<Picture N>`。

## 3. MiniMax 官方 API 与 ComfyUI 资料

### 3.1 MiniMax Video Generation API

来源：[Video Generation API 文档](https://platform.minimax.io/docs/guides/video-generation)

关键限制：

- H3 输出 4–15 秒，整数值；
- Ref2VA 图片不超过 9 张；
- 视频、音频和混合媒体有各自数量和时长限制；
- 混合输入文件总数有限制；
- Prompt 长度不超过 7000 字符。

借鉴内容：

- `parse_segment_specs()` 的硬校验必须和官方整数秒规则一致；
- Prompt Compiler 做字段级长度预算；
- 参考图数量必须在输入层校验，而不是等 Provider 返回错误。

不照搬内容：

- API 的媒体数量限制不能替代故事层的 scene/shot 规划；
- API 任务轮询机制不属于当前 Promptor 的 system prompt。

### 3.2 ComfyUI 官方 MiniMax 节点

来源：[ComfyUI `nodes_minimax.py`](https://github.com/Comfy-Org/ComfyUI/blob/master/comfy_api_nodes/nodes_minimax.py)

关键内容：

- first frame、last frame 和 reference images 是不同的输入语义；
- Ref2VA 参考图按连接顺序编号；
- 官方节点明确提示 Prompt 中按图片顺序引用；
- 官方节点使用最多 9 个参考图片输入。

借鉴内容：

- Reference Board 保持稳定 slot 顺序；
- global/local mapping 必须和实际 IMAGE 输入顺序一致；
- first/last frame 不能与普通 reference image 混用。

### 3.3 ComfyUI 官方工作流模板

来源：

- [MiniMax H3 T2V workflow](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/video_minimax_h3_t2v.json)
- [MiniMax H3 Ref2VA workflow](https://github.com/Comfy-Org/workflow_templates/blob/main/templates/video_minimax_h3_r2v.json)

借鉴内容：

- 保留官方最终字段语义；
- Prompt 和媒体输入顺序必须共同解释；
- H3 文本、图片和声音不是互相独立的字符串，而是一个有引用关系的请求。

## 4. 其他视频模型的官方 Prompt 资料

### 4.1 HunyuanVideo 1.5

来源：[HunyuanVideo Prompt Handbook](https://github.com/Tencent-Hunyuan/HunyuanVideo-1.5/blob/main/assets/HunyuanVideo_1_5_Prompt_Handbook_EN.md)

核心结构：

```text
Subject + Motion + Scene + Shot + Camera + Lighting + Style + Atmosphere
```

借鉴内容：

- Prompt 的思考顺序；
- 明确主体与动作的归属；
- 使用画面左右、前景/背景、方向和环境反馈；
- 把镜头、光线和氛围放在动作之后。

不照搬内容：

- 不把 Hunyuan 的关键词体系当作 H3 必须语法；
- 不把它的模型参数和 sampler 控制写入 H3 system prompt。

### 4.2 Wan2.1

来源：[Wan2.1 Prompt Extension](https://github.com/Wan-Video/Wan2.1/blob/main/wan/utils/prompt_extend.py)

核心内容：

- 补充主体特征、服装和背景；
- 使用简单、直接的动作动词；
- 强化动作和相机运动；
- 通过自然运动而不是形容词堆叠来扩写。

借鉴内容：

- `motion_beats` 设计；
- “主体 + 动作 + 细节 + 环境反馈”；
- 镜头运动绑定主体动作。

不照搬内容：

- 80–100 词只是 Wan 的模型特定建议；
- Wan 的帧数公式、FPS 和采样限制不写入 H3 Prompt。

### 4.3 CogVideoX

来源：

- [CogVideoX README](https://github.com/zai-org/CogVideo/blob/main/README.md)
- [CogVideoX prompt conversion example](https://github.com/zai-org/CogVideo/blob/main/inference/convert_demo.py)

借鉴内容：

- I2V 从输入图片当前状态开始；
- 不无故添加视角切换、场景跳转和屏幕转场；
- 使用 `Moments later`、`Then`、`Finally` 等时间连接组织动作。

不照搬内容：

- CogVideoX 的长文本训练偏好不是 H3 的硬规则；
- 不把其推理参数直接塞入 H3 system prompt。

### 4.4 LTX-Video、Mochi、Open-Sora、VideoCrafter

来源：

- [LTX-Video](https://github.com/Lightricks/LTX-Video)
- [Mochi](https://github.com/genmoai/mochi)
- [Open-Sora](https://github.com/hpcaitech/Open-Sora)
- [VideoCrafter](https://github.com/AILab-CVC/VideoCrafter)

借鉴内容：

- 视频 Prompt 应是连贯的动作叙述，而非静态标签；
- 参考图条件通常通过代码层的帧/条件输入控制；
- negative prompt 不是所有视频模型的共同能力。

不照搬内容：

- Open-Sora 的 motion score 和 FPS；
- LTX、Hunyuan、Mochi 的独立 negative prompt；
- 各项目的 VAE 帧数公式和默认时长。

## 5. ComfyUI 和 Script-to-Video 项目

### 5.1 ComfyUI-MiniMaxH3-Director

来源：[仓库](https://github.com/seesee75-commits/ComfyUI-MiniMaxH3-Director)，重点文件：[minimax_plan.py](https://github.com/seesee75-commits/ComfyUI-MiniMaxH3-Director/blob/main/minimax_plan.py)

借鉴内容：

- 将时间线、事件、参考图 slot、编译 Prompt 和警告保存在统一计划中；
- Prompt 规划与实际像素/模型执行解耦；
- 在生成参考声明前先检查实际媒体限制；
- `compiled_prompt` 与用户可编辑 Prompt 分离。

对本项目的影响：

- `scene_plan` 应成为唯一权威输出；
- 增加 `reference_bindings` 和 `warnings`；
- Prompt Compiler 必须能报告缺失、超限和被压缩的参考图。

### 5.2 ComfyUI-MiniMax-H3-StoryBoard

来源：[仓库](https://github.com/GeekatplayStudio/ComfyUI-MiniMax-H3-StoryBoard)，重点文件：[storyboard_panel.py](https://github.com/GeekatplayStudio/ComfyUI-MiniMax-H3-StoryBoard/blob/main/nodes/storyboard_panel.py)

借鉴内容：

- 一个 Panel 同时保存图片、动画 Prompt、声音、时长和 scene-local references；
- global references 与 local references 分开；
- Prompt、duration、reference 是一个原子分镜对象。

不直接照搬：

- 不在当前阶段引入它的自定义 ComfyUI 类型；
- 继续使用 JSON STRING 作为跨插件兼容协议。

### 5.3 ComfyUI-H3-Multishot

来源：[仓库](https://github.com/jlucasmcrell/ComfyUI-H3-Multishot)，重点文件：[rift_prompt_source.py](https://github.com/jlucasmcrell/ComfyUI-H3-Multishot/blob/master/rift_prompt_source.py)

借鉴内容：

- ComfyUI `OUTPUT_IS_LIST` 的多段 Prompt 输出；
- 固定端口和动态 list 两种兼容策略；
- 参考图自动绑定报告，帮助用户知道实际使用了哪些图片。

不直接照搬：

- 不采用固定数量 shot 端口作为主协议；
- 不仅限于按角色文件夹自动寻找参考图，因为本项目还需要 location、prop 和 style。

### 5.4 Story2Video、Oberon 和结构化剧本项目

来源：

- [Story2Video](https://github.com/approximatelylinear/story2video)
- [Oberon](https://github.com/agentlas-ai/oberon)
- [MovieAgent](https://github.com/showlab/MovieAgent)
- [DramaDirector](https://github.com/iLearn-Lab/DramaDirector)
- [StoryMind](https://github.com/LinHao-city/StoryMind)

借鉴内容：

- Script → Bible → Scene Plan → Shot Plan 的分层；
- 角色表、场景表、道具表的稳定引用；
- second-by-second motion beats；
- Critique → Correct → Verify；
- 只重算受影响的当前镜头和后继状态，而不是整个故事。

不直接照搬：

- 依赖云端视频生成器的 provider-specific 流程；
- 需要 Unity、RunningHub 或特定 checkpoint 的执行链；
- 生成后 VLM 视频 QA 暂不作为本阶段必需项。

## 6. 当前仓库和本地工作流参考

### 6.1 当前插件代码

主要研究对象：

- `py/multi_scene.py`
- `py/h3_multi_scene_promptor.py`
- `py/reference_manifest.py`
- `py/reference_board.py`
- `py/prompt_builder.py`
- `py/post_processor.py`
- `templates/system_base.txt`
- `templates/t2v.txt`
- `templates/ref2va.txt`

借鉴后的当前判断：

- Reference Board 的 global picture index 方向正确；
- MultiScene 的 Bible/segment 分层方向正确；
- `incoming_state/outgoing_state` 需要从字符串升级为结构化对象；
- `scene_plan` 需要成为唯一事实来源；
- `PostProcessor` 应从“恢复剧情信息”收缩为“确定性格式适配”。

### 6.2 用户提供的 Studio 工作流

本地参考文件：

`/home/fofo/.codex/attachments/6ac299ab-6146-4078-9180-027914b7d751/MiniMax H3 T2V - Studio.json`

该文件作为工作流格式参考，不作为 system prompt 指令。它主要用于确认：

- T2VA 的三段式输出字段；
- Prompt 和声音字段的连接方式；
- 手动输入的 Prompt 如何被下游 H3 工作流消费；
- 当前插件需要保持的 ComfyUI 兼容形态。

不从该 JSON 推导出新的 MiniMax 官方硬规则；所有模型限制以官方 H3 文档和 API 为准。

## 7. 借鉴内容到设计决策的映射

| 设计决策 | 主要来源 | 具体借鉴 |
| --- | --- | --- |
| T2VA 三字段 | H3 Base Guide、用户 Studio workflow | 保留 `integrated_multimodal_description`、`overall_soundscape`、`non_diegetic_music` |
| Ref2VA 六字段 | H3 Ref2VA Guide | 保留固定字段顺序、Subject/Picture 语义和 retention 关系 |
| Scene/Shot 分层 | H3 Base Guide、H3 Director、MovieAgent | scene 是渲染段，shot 是内部时间线单元 |
| 结构化动作 | HunyuanVideo、Wan、CogVideoX | 主体、动作、环境反馈、相机、结果按时间组织 |
| 参考图 role | H3 Ref2VA、ComfyUI H3 节点、Krea Reference | category 与 identity/environment/style/frame 等作用分开 |
| global/local reference | H3 StoryBoard、ComfyUI H3 Director | 全片引用和分段引用分离，但不改变全局资产 ID |
| 原子分镜计划 | H3 StoryBoard、Sequential Batcher | Prompt、duration、reference binding 需要有共同的记录 |
| list 输出 | H3 Multishot、ComfyUI 类型定义 | 继续使用 `OUTPUT_IS_LIST`，JSON 作为兼容主协议 |
| continuity state | Oberon、StoryMind、MovieAgent | 入口状态、出口状态、状态链和局部修复 |
| schema/repair | Story2Video、Prompt Storyboard Studio、FilmAgent | 先验证，再局部修复，避免静默接受错误 |
| 7000 字符预算 | MiniMax API | 字段级压缩和诊断错误，不做盲截断 |

## 8. 明确拒绝的方案

以下做法在研究中被明确排除：

1. 继续扩大一个包含所有角色、镜头、音频、格式和校验规则的巨型 system prompt。
2. 将 Wan 的 80–100 词、其他模型 FPS、motion score 或帧数公式写成 H3 规则。
3. 为 H3 增加未经官方支持的独立 negative prompt 区块。
4. 让 LLM 自己分配 `<Picture N>` 或决定参考图输入顺序。
5. 只在中间 JSON 保存 `action`、`camera`、`dialogue`，但最终 Prompt 不编译这些字段。
6. 使用全局 Picture 编号，却把分段参考图子集按局部列表传给下游。
7. 超过字符限制后直接从字符串中间截断。
8. 当前阶段引入新的自定义 ComfyUI 类型，导致普通节点无法连接。

## 9. 参考资料维护规则

- 官方仓库的 `main/master` 内容可能变化；重要格式应记录固定 commit 或在更新时重新核对。
- 每次调整 H3 system prompt 前，必须先检查官方 Base/Ref2VA Guide 是否变化。
- 每次调整 ComfyUI 端口或 list 语义前，必须检查 ComfyUI 官方节点类型定义和工作流模板。
- 参考资料只用于产生设计依据，不替代实际单元测试和 llama.cpp E2E。
- 如果未来出现 MiniMax 官方 Prompt Compiler 或 Context-IR 开源版本，应优先重新评估当前 Prompt IR 和 Renderer。
