# 多场景剧本创作与 MiniMax H3 Prompt 优化开发文档

## 1. 文档信息

| 项目 | 内容 |
| --- | --- |
| 文档状态 | Proposed，研究结论转开发方案 |
| 研究日期 | 2026-08-21 |
| 目标版本 | 下一版多场景 Prompt 管线 |
| 当前实现基线 | `v1.4.0`，`H3_Reference_Board` + `H3_MultiScene_Promptor` |
| 目标运行环境 | ComfyUI、远程/本地 LLM Provider、本地 llama.cpp 多模态模型 |
| 主要约束 | 不破坏旧节点；兼容 `IMAGE`、`STRING`、ComfyUI list 语义；保留 T2VA/Ref2VA 输出格式 |
| 研究参考 | [研究参考资料与借鉴说明](multi-scene-prompt-references.md) |

本文档定义开发前必须共同确认的最佳方案。它不是单纯的 Prompt 文案，而是“剧本规划、参考图绑定、连续性状态和 H3 最终 Prompt 编译”的完整开发协议。

## 2. 执行摘要

当前插件已经具备正确的产品方向：

```text
参考图分析 → 通用 Production Bible → 分段生成 → 连续性状态 → H3 Prompt 输出
```

但现有实现仍然把太多职责压缩在少量自然语言字段中，导致以下风险：

- system prompt、JSON schema 和最终 H3 文本之间存在漂移；
- 模型返回的 `action`、`camera`、`dialogue` 可能没有完整进入最终 Prompt；
- `incoming_state` / `outgoing_state` 是自由文本，无法做字段级连续性校验；
- 参考图只有 `category`，没有明确的作用、继承策略和时间范围；
- 分段只返回全局 `<Picture N>` 时，传给下游的图片子集可能产生编号错位；
- 超过 7000 字符时直接截断，可能损坏 H3 的字段结构；
- 旧版 `PromptBuilder` 与新版 `MultiScenePromptEngine` 使用两套不统一的 system prompt。

最佳方案不是继续扩大一个巨型 system prompt，而是建立一个有明确 Seam 的深模块：

```text
用户剧本 / 主题 / 时长 / 参考图
              │
              ▼
       Story Planning Module
              │  Stable Prompt IR
              ▼
      Continuity & Schema Gate
              │  Validated Shot Plan
              ▼
       Deterministic H3 Renderer
              │
       ┌──────┴────────┐
       ▼               ▼
   T2VA 输出       Ref2VA 输出
```

### 推荐的核心决策

1. `story` 表示完整故事或主题。
2. `scene` 表示一个可独立生成的 4–15 秒视频段。
3. `shot` 表示 scene 内部的镜头切换和时间线单元。
4. `scene_plan` 是唯一权威的结构化数据；独立的 `scene_prompts`、`scene_durations` 只是便捷输出。
5. 参考图的“分类”和“作用”分开存储：`category + role + policy + scope`。
6. 角色、场景、道具和风格都建立稳定 ID，不允许每个镜头重新发明描述。
7. LLM 负责分析和规划；最终 H3 文本由确定性 Compiler 负责组装和校验。
8. 校验失败只修复最小范围的 artifact，不静默接受不完整结果。

## 3. 目标与非目标

### 3.1 目标

- 从一个主题或剧本生成多个 scene。
- 单独生成全片通用描写，再生成每个 scene 的具体动作和镜头。
- 支持角色、场景、道具、风格和其他参考图片。
- 让参考图能够按全局或 scene 局部范围绑定。
- 支持 T2VA 和 Ref2VA 的 MiniMax H3 兼容格式。
- 输出完整故事、分段 Prompt、分段时长、选中段 Prompt、结构化计划和参考图绑定。
- 保留当前本地 llama.cpp 的文字和图片输入能力。
- 让 system prompt、schema、校验和最终 Prompt 具有单一事实来源。

### 3.2 非目标

- 不声称复刻 MiniMax 私有的 H3-Context-IR。
- 不把 Wan、HunyuanVideo、LTX 或 Open-Sora 的采样器参数写进 H3 Prompt。
- 不增加 Stable Diffusion 式的通用 negative prompt 端口。
- 不在当前阶段引入必须依赖新版 ComfyUI 的自定义 `SHOT_PLAN` 类型。
- 不把自动生成视频、剪辑、VLM 视频质量评估作为本阶段的必需功能。

## 4. 领域术语

| 术语 | 定义 | 约束 |
| --- | --- | --- |
| Story | 完整故事、主题或剧本输入 | 可以包含多个 scene |
| Scene | 一个可独立送入 H3 生成的时间段 | 当前 H3 约束为 4–15 秒整数秒 |
| Shot | Scene 内部的镜头单元 | 用于描述 cut time、镜头和动作阶段 |
| Production Bible | 全片稳定事实集合 | 不写具体 scene 动作 |
| Entity | Bible 中可被稳定引用的角色、地点、道具、风格等对象 | 必须有稳定 `entity_id` |
| Reference Asset | 用户提供的图片或其他媒体 | 由确定性代码分配 `asset_id` 和图片标签 |
| Reference Role | 参考图在生成中的作用 | 与 `category` 分开 |
| Prompt IR | Provider-neutral 的结构化制作计划 | 是 LLM 和 Renderer 之间的 Seam |
| H3 Renderer | 将 Prompt IR 编译为 T2VA/Ref2VA 文本的 Module | 不重新做剧情决策 |
| Continuity State | 一个 shot 结束时可被下一 shot 继承的状态 | 结构化、可比较、可修复 |

## 5. 总体架构

### 5.1 模块关系

```mermaid
flowchart TD
    A[ComfyUI 输入] --> B[Reference Board]
    A --> C[Story Request]
    B --> D[Reference Manifest]
    C --> E[MultiScene Prompt Engine]
    D --> E
    E --> F[Reference Analyst Adapter]
    F --> G[Entity Profiles]
    G --> H[Bible Builder Adapter]
    C --> H
    H --> I[Production Bible]
    I --> J[Scene and Shot Planner Adapter]
    C --> J
    J --> K[Prompt IR / Shot Plan]
    K --> L[Deterministic Schema Validator]
    L -->|valid| M[Continuity Critic]
    L -->|invalid| N[Local Repair Adapter]
    N --> J
    M -->|valid| O[H3 Prompt Compiler]
    M -->|invalid| N
    O --> P[T2VA / Ref2VA Prompt]
    K --> Q[scene_plan JSON]
    Q --> R[ComfyUI Outputs]
```

### 5.2 深模块设计

本方案使用以下架构术语：

- `MultiScenePromptEngine` 是面向 ComfyUI 的深 Module。
- 其公共 Interface 只暴露一次完整的 Story Request 和一次完整的 MultiScene Result。
- LLM、llama.cpp、OpenAI、Gemini 等 Provider 是同一 Seam 上的 Adapter。
- Reference Analyst、Bible Builder、Planner 和 Critic 是内部 Implementation，不应全部暴露成 ComfyUI 节点。
- H3 Renderer 是独立 Seam，未来可以替换为其他视频模型 Renderer，而不重写剧本规划。
- 深度带来的 Leverage 是：参考图、连续性、校验、格式兼容只实现一次，旧节点、新节点和测试共同复用。
- Locality 是：H3 格式变化集中在 Renderer；ComfyUI 端口变化集中在 Adapter；剧情规划变化集中在 Planner。

## 6. 公共 Interface

### 6.1 Story Request

建议将当前多个松散参数在内部归一化为一个请求对象。ComfyUI 端口仍可保持现状，由 Adapter 负责组装。

```json
{
  "description": "用户主题或剧本",
  "output_language": "English",
  "total_duration_seconds": 12,
  "segments": [
    {
      "id": "scene_01",
      "duration_seconds": 5,
      "brief": "角色在车站发现遗失的箱子"
    },
    {
      "id": "scene_02",
      "duration_seconds": 7,
      "brief": "角色打开箱子并作出反应"
    }
  ],
  "continuity_mode": "Continuous",
  "prompt_format": "Ref2VA",
  "references": "ReferenceManifest JSON"
}
```

### 6.2 MultiScene Result

```json
{
  "version": 2,
  "story_core": "...",
  "production_bible": {},
  "scene_plan": {},
  "full_story_prompt": "...",
  "scene_prompts": ["...", "..."],
  "scene_durations": [5, 7],
  "selected_scene_prompt": "...",
  "selected_scene_duration": 5,
  "reference_bindings": {},
  "warnings": [],
  "degraded": false
}
```

错误必须是可诊断的结构化结果，不能用看似正常的普通文本替代失败状态。

## 7. 参考图数据模型

### 7.1 Reference Asset

```json
{
  "asset_id": "ref_slot_02_frame_00",
  "picture_index": 1,
  "picture_tag": "<Picture 1>",
  "source_slot": 2,
  "frame_index": 0,
  "media_type": "image",
  "category": "character",
  "role": "identity",
  "policy": "preserve",
  "name": "Alice",
  "scope": ["global"],
  "note": "保持脸部、发型和红色外套",
  "analysis": {
    "visible_facts": "...",
    "uncertainties": []
  }
}
```

### 7.2 Category、Role、Policy

`category` 表示“这是什么”：

```text
character / location / prop / style / other
```

`role` 表示“它用来做什么”：

```text
identity
appearance
environment
composition
lighting
style
material
shape
motion
first_frame
last_frame
```

`policy` 表示“继承方式”：

```text
preserve       尽量保持原始特征
borrow         借鉴视觉特征，但不是同一主体
transfer       把特定属性转移到目标主体
reference      作为构图、风格或环境参考
```

### 7.3 全局编号和局部输入的规则

必须避免以下错误：

```text
Prompt 使用 <Picture 3>
但下游实际只收到一张图片
```

采用以下规则：

1. 故事级 `scene_plan` 保存全局 `asset_id` 和全局 `picture_tag`。
2. 如果某个 scene 只传参考图子集，则为该次 H3 请求建立局部映射。
3. 局部输出同时保存 `global_picture_tag` 和 `local_picture_tag`。
4. 送给 H3 的最终 Prompt 只能使用与实际媒体输入顺序一致的局部标签。
5. `selected_scene_reference_images` 和 `selected_scene_reference_manifest` 必须是同一个局部编号协议。

## 8. Production Bible 数据模型

Bible 只存放全片稳定事实，不存放具体 scene 的动作。

```json
{
  "story_core": {
    "logline": "...",
    "theme": "...",
    "dramatic_arc": "..."
  },
  "entities": {
    "characters": [
      {
        "id": "char_alice",
        "name": "Alice",
        "identity_lock": "...",
        "wardrobe_lock": "...",
        "voice": "...",
        "source_refs": ["ref_slot_02_frame_00"],
        "allowed_changes": ["wet hair after rain"]
      }
    ],
    "locations": [
      {
        "id": "loc_station",
        "name": "夜间车站",
        "spatial_anchors": "...",
        "lighting_lock": "...",
        "source_refs": ["ref_slot_01_frame_00"]
      }
    ],
    "props": [
      {
        "id": "prop_suitcase",
        "appearance_lock": "红色硬壳箱",
        "initial_state": "closed",
        "allowed_transitions": ["closed -> opened"],
        "source_refs": ["ref_slot_03_frame_00"]
      }
    ]
  },
  "visual_style": {},
  "audio_style": {},
  "continuity_rules": []
}
```

## 9. Scene、Shot 和时间线

### 9.1 Scene

Scene 是送入 H3 的 4–15 秒独立段落。每个 scene 必须有：

- `id`
- `duration_seconds`
- `start_seconds`
- `end_seconds`
- `brief`
- `incoming_state`
- `outgoing_state`
- `shots`
- `reference_bindings`

### 9.2 Shot

```json
{
  "id": "scene_01_shot_01",
  "scene_id": "scene_01",
  "start_seconds": 0.0,
  "end_seconds": 5.0,
  "duration_seconds": 5.0,
  "purpose": "建立角色与箱子的关系",
  "script_refs": ["scene_01.beat_01"],
  "participants": ["char_alice", "prop_suitcase"],
  "composition": {
    "shot_size": "medium",
    "screen_positions": "Alice right, suitcase left"
  },
  "camera": {
    "movement": "slow push-in",
    "speed": "slow",
    "axis": "platform_to_exit"
  },
  "motion_beats": [
    {"time": "0.0-1.2", "action": "Alice notices the suitcase"},
    {"time": "1.2-3.8", "action": "Alice walks toward it"},
    {"time": "3.8-5.0", "action": "Her hand stops above the handle"}
  ],
  "dialogue": [],
  "audio": {
    "diegetic": "...",
    "soundscape": "...",
    "music": "..."
  },
  "references": ["ref_slot_02_frame_00", "ref_slot_03_frame_00"],
  "incoming_state": {},
  "outgoing_state": {}
}
```

### 9.3 动作规则

- 一个连续 shot 只安排一个主要动作目标。
- 复杂动作拆成 3–4 个可观察的微动作。
- 每个微动作必须说明执行者、对象、方向和结果。
- 使用“首先、随后、同时、最后”等时间关系。
- 动作必须在实际 shot 时长内完成。
- 不要同时要求互相冲突的镜头运动，例如 `static` 和 `rapid orbit`。
- 如果只是改变景别或角度，优先使用相机运动，不要无必要切镜。
- 切镜必须引入新的主体、空间、状态、视角或时间信息。

## 10. Continuity State

```json
{
  "location_id": "loc_station",
  "time_of_day": "night",
  "weather": "light rain",
  "lighting": "cold blue key from camera-left",
  "screen_axis": "platform_to_exit",
  "characters": {
    "char_alice": {
      "screen_position": "right",
      "facing": "left",
      "pose": "standing beside the suitcase",
      "action_phase": "hand above handle",
      "emotion": "hesitant",
      "wardrobe": "locked"
    }
  },
  "props": {
    "prop_suitcase": {
      "screen_position": "left of Alice",
      "state": "closed",
      "held_by": null
    }
  },
  "camera": {
    "shot_size": "medium",
    "lens_language": "natural perspective",
    "movement": "slow push-in"
  },
  "audio": {
    "ambience": "distant train hum and rain",
    "music_phase": "tension rising"
  }
}
```

连续模式下必须验证：

```text
scene[n].outgoing_state == scene[n+1].incoming_state
```

如果发生变化，必须由当前 scene 的 action 或 transition 显式解释，例如：

```text
prop_suitcase: closed -> opened
location: platform -> train interior
```

## 11. System Prompt 分层设计

### 11.1 Reference Analyst System Prompt

职责：事实观察，不进行剧情创作。

核心约束：

```text
You are a factual visual reference analyst.
Describe only observable visual facts.
Do not invent biography, hidden events, or unsupported relationships.
Separate identity, appearance, environment, composition, lighting, and uncertainty.
Return JSON only.
```

必须输出：

```json
{
  "asset_id": "...",
  "category": "character",
  "visible_facts": "...",
  "stable_traits": [],
  "spatial_anchors": [],
  "state": {},
  "uncertainties": []
}
```

### 11.2 Bible Builder System Prompt

职责：建立全片稳定事实。

核心约束：

```text
You are a screenplay developer and production-bible editor.
Separate stable facts from scene-specific events.
Create stable IDs for characters, locations, props, and style anchors.
Do not put per-scene actions in the production bible.
Do not overwrite a reference fact with an unsupported invention.
Return JSON only.
```

### 11.3 Scene / Shot Planner System Prompt

职责：生成当前 scene 的结构化镜头计划，不直接输出长 H3 文本。

核心约束：

```text
You are a film director and shot planner working from a locked production bible.
The production bible contains stable facts; the current scene contains only new events.
Plan observable, physically continuous actions that fit the exact duration.
Each shot has one primary action goal and one primary camera movement.
Every action names its actor, object, direction, and result.
Every referenced asset must use an existing asset_id.
The next scene must be able to begin from the outgoing state.
Return valid JSON only; never return prose outside the schema.
```

### 11.4 Continuity Critic System Prompt

职责：只检查和修复，不重新创作整个故事。

检查项目：

1. 角色身份、服装和稳定特征。
2. 场景空间、时间、天气和光线。
3. 道具状态和持有者。
4. 画面左右、视线和屏幕轴线。
5. 动作阶段是否连续。
6. 镜头运动是否冲突。
7. 对白是否超出时长。
8. 参考图是否属于当前 scene。
9. Prompt 是否包含不存在的 `<Picture N>`。
10. shot 时间线是否有 gap 或 overlap。

输出：

```json
{
  "valid": false,
  "violations": [
    {
      "code": "PROP_STATE_MISMATCH",
      "severity": "error",
      "field": "props.prop_suitcase.state",
      "expected": "closed",
      "actual": "opened",
      "repair": "restore closed state or add an explicit opening action"
    }
  ],
  "repair_scope": "current_shot"
}
```

### 11.5 H3 Renderer Contract

H3 Renderer 不应该重新决定故事内容，只负责把合法 Prompt IR 编译成官方格式。

T2VA：

```text
integrated_multimodal_description:
...

overall_soundscape:
...

non_diegetic_music:
...
```

Ref2VA：

```text
subject_definitions:
...

summary:
...

retention_analysis:
...

detailed_description:
...

overall_soundscape:
...

non_diegetic_music:
...
```

## 12. H3 Prompt 编译规则

### 12.1 Reference Label

- `<Subject N>` 表示要在目标视频中复用的内容单元，可以是角色、环境、道具、风格、动作或姿态。
- `<Picture N>` 表示具体图片、构图锚点或关键帧。
- `<Video N>` 表示动作、剪辑节奏或视频结构来源。
- `<Audio N>` 表示声音或音色来源。
- 标签的含义在所有字段中必须保持不变。
- 标签必须由代码分配，LLM 只能选择已有标签。

### 12.2 时间线

- 第一 shot 不写时间戳。
- 后续 shot 使用严格递增的 cut time。
- 所有 cut time 必须在当前 scene 时长内。
- scene 的总时长由程序验证，而不是由模型决定。
- 内部可以保存 `start_seconds/end_seconds`，最终 H3 文本按官方 cut time 规则编译。

### 12.3 视觉、动作和镜头

`integrated_multimodal_description` 的推荐顺序：

```text
初始构图
→ 主体稳定特征
→ 空间关系
→ 动作链
→ 环境反馈
→ 镜头运动
→ 结果或反应
→ 对白与同步声音
```

### 12.4 音频

- `overall_soundscape`：环境声、动作声、非语言人声。
- `non_diegetic_music`：角色不可听见的背景音乐。
- 与动作同步的声音可以留在 `integrated_multimodal_description`，并在 `overall_soundscape` 中总结。
- 对白使用稳定的 `(S1)`、`(S2)` speaker ID。
- 用户提供的对白不得被自动翻译或改写。

### 12.5 负面约束

不创建通用 negative prompt 区块。改写为正向保持条件：

```text
保持角色脸部身份、发型、服装颜色和身体比例稳定。
保持背景空间结构和主要光源连续。
动作沿连续、物理一致的轨迹完成。
相机保持单一视角，不发生无意的跳切。
```

只有在某个下游 Provider 明确支持独立 negative prompt 时，才由 Provider Adapter 生成短的、模型特定的负面字段。

### 12.6 长度预算

- Prompt 编译前先估算所有字段长度。
- 先压缩重复的 Bible 描述，再压缩非关键修饰词。
- 不得从字符串中间盲截断。
- 如果压缩后仍超过限制，返回 `PROMPT_LENGTH_EXCEEDED` 并保留诊断信息。
- T2VA/Ref2VA 字段必须完整存在。

## 13. ComfyUI 兼容方案

### 13.1 节点数量

保持两个公共节点：

1. `H3_Reference_Board`
2. `H3_MultiScene_Promptor`

Reference Analyst、Bible Builder、Planner、Critic 和 Renderer 都作为内部 Module，不增加新的公共节点，避免工作流复杂化。

### 13.2 端口兼容

- 不改变旧节点 ID。
- 不重排已有 `RETURN_TYPES`。
- 新输出只追加在末尾。
- `scene_plan` 和 `reference_bindings` 使用 `STRING` JSON。
- `scene_prompts` 和 `scene_durations` 保持 list 输出。
- `selected_scene_*` 保持标量输出。
- `IMAGE` 使用 ComfyUI 原生批次语义。
- `INPUT_IS_LIST` / `OUTPUT_IS_LIST` 的长度必须和实际输入输出一致。

建议新增的末尾输出：

```text
reference_bindings: STRING
warnings: STRING
```

如果暂时不增加端口，至少将这两个字段加入 `scene_plan` JSON。

### 13.3 本地 llama.cpp

- 保留当前 OpenAI-compatible HTTP Adapter。
- 参考图分析继续使用多模态请求。
- 参考图分析的 system prompt 和故事规划的 system prompt 分离。
- mmproj 不由插件管理；插件只在 Provider Adapter 层报告图片输入错误。
- 真实 llama.cpp E2E 必须覆盖：纯文本、多段生成、至少一张角色/场景参考图、图片请求 payload、Ref2VA 标签。

## 14. 校验与局部修复

### 14.1 确定性校验

- JSON 可解析。
- 必填字段存在且类型正确。
- Scene ID 和 Shot ID 唯一。
- 分段时长为整数且在 4–15 秒。
- 分段时长总和等于总时长。
- shot 起止时间无 gap、无 overlap。
- 所有 `asset_id` 存在。
- 所有标签属于当前媒体输入。
- `incoming_state` 与前一段 `outgoing_state` 一致。
- 最终 Prompt 字段顺序正确且字符数不超限。

### 14.2 局部修复策略

| 错误范围 | 修复范围 |
| --- | --- |
| JSON 字段缺失 | 当前 artifact |
| 当前 shot 动作过载 | 当前 shot |
| 当前 scene 连续性错误 | 当前 scene 和其后继状态 |
| Bible 稳定事实改变 | 所有受影响的后继 scene |
| 标签/图片数量错误 | 当前媒体绑定和 Prompt 编译 |
| Prompt 过长 | 当前 Prompt IR 的冗余字段 |

默认最多进行 2–3 次 repair。超过次数后输出 `degraded=true` 和完整错误清单，不静默返回未经验证的结果。

## 15. 实施计划

### Phase 0：文档和测试基线

- 固化本开发文档和参考资料。
- 建立最小 golden story fixture。
- 记录当前输出作为兼容基线。

### Phase 1：Prompt IR 与数据模型

建议新增内部 Module：

```text
py/prompt_ir.py
py/prompt_contracts.py
py/continuity.py
```

职责：

- 定义 Reference Asset、Bible、Scene、Shot、State。
- 为 JSON 做确定性 schema 校验。
- 定义 global/local picture mapping。

### Phase 2：统一 system prompt

建议新增：

```text
py/prompt_stages.py
```

统一管理：

- Reference Analyst prompt；
- Bible Builder prompt；
- Scene Planner prompt；
- Continuity Critic prompt。

旧版 `PromptBuilder` 和新版 `MultiScenePromptEngine` 应通过同一个 Prompt Contract 共享规则，而不是继续维护两套互相漂移的长字符串。

### Phase 3：Planner 和 Renderer 解耦

改造 `py/multi_scene.py`：

- LLM 先生成 Prompt IR；
- Validator 校验 IR；
- Renderer 将 IR 编译为 H3 文本；
- `PostProcessor` 只做最后格式清理，不再承担剧情信息恢复。

### Phase 4：参考图绑定

改造 `py/reference_manifest.py` 和 `py/reference_board.py`：

- 增加 role、policy、timing/focus 等元数据；
- 增加 global/local mapping；
- 让选中段 IMAGE 和 manifest 始终同编号；
- 为非法或缺失参考图输出 warning/error。

### Phase 5：ComfyUI 输出和兼容

改造 `py/h3_multi_scene_promptor.py`：

- 保持旧端口顺序；
- 追加 `reference_bindings` 和 `warnings`；
- 保留完整、列表、标量三类输出；
- 验证 `INPUT_IS_LIST` 和 `OUTPUT_IS_LIST`。

### Phase 6：测试和回归

新增测试：

- Prompt IR schema；
- 非连续 Picture index；
- location + character + prop 混排；
- global/local reference mapping；
- state continuity；
- shot timeline gap/overlap；
- H3 T2VA/Ref2VA 字段完整性；
- 7000 字符压缩和错误；
- 旧工作流节点注册；
- llama.cpp 图片 E2E；
- golden prompt 稳定性。

## 16. 验收标准

### 功能验收

- 一个主题可以产生多个 scene。
- 每个 scene 有明确秒数和全局时间线。
- 通用 Bible 与具体 scene 描写分开。
- 角色、场景、道具和风格可以独立引用。
- 参考图可以按类别、作用和范围绑定。
- 完整输出和分段输出来自同一个 `scene_plan`。
- T2VA 和 Ref2VA 格式符合 H3 规范。

### 质量验收

- 不出现不存在的 `<Picture N>`。
- 不出现参考图局部编号错位。
- 连续 scene 的状态可以被机器比较。
- 动作、镜头和对白不会只存在于被丢弃的中间字段。
- 超长 Prompt 不会被静默截断。
- LLM 失败会返回可诊断错误或局部修复结果。

### 兼容验收

- 旧节点 ID 和旧工作流仍可加载。
- ComfyUI list 输入输出行为不改变。
- 本地 llama.cpp 文字请求和图片请求均可用。
- 单元测试、ComfyUI 注册测试和真实 llama.cpp E2E 全部通过。

## 17. 风险与处理

| 风险 | 处理方案 |
| --- | --- |
| H3-Context-IR 私有 | 不声称复刻；通过 Prompt IR、官方格式和校验提高可控性 |
| LLM 返回格式漂移 | schema validator + 局部 repair |
| 参考图编号错位 | global/local mapping + 编译前映射校验 |
| Prompt 过长 | 字段级预算、压缩和明确错误 |
| 中文/英文输出差异 | 结构化字段内部统一；最终 renderer 按语言策略输出 |
| 过度规划造成动作僵硬 | 每个 shot 限制一个主要动作，允许用户覆盖导演启发式 |
| ComfyUI 版本差异 | 继续使用 STRING JSON 和原生 IMAGE，不强依赖自定义类型 |
| 额外 LLM 调用增加耗时 | Critic 只在需要时执行；Provider Adapter 支持关闭或降低校验级别 |

## 18. 默认决策

如果没有新的产品约束，实施时采用以下默认值：

1. Scene 是 4–15 秒的渲染段，Shot 是 Scene 内部时间线单元。
2. `scene_plan` 是唯一权威数据。
3. Reference Board 的 category 和 role 分开。
4. T2VA/Ref2VA 由 Renderer 决定最终格式，不由 Planner 直接拼长文本。
5. schema/continuity 错误默认进行最多 2 次局部修复。
6. 不增加第三个公共 ComfyUI 节点。
7. 默认保留本地 llama.cpp 作为多模态参考图分析 Provider。
