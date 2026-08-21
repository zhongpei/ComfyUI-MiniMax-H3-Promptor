# 开发文档索引

本目录记录 MiniMax H3 多场景剧本创作、参考图绑定和 Prompt 编译的设计方案及研究依据。

## 文档

1. [多场景剧本创作与 MiniMax H3 Prompt 优化开发文档](multi-scene-prompt-development.md)
   - 最佳方案、模块接口、数据模型、system prompt 分层、H3 编译规则、ComfyUI 兼容、校验、测试和实施计划。
2. [研究参考资料与借鉴说明](multi-scene-prompt-references.md)
   - MiniMax H3 官方资料、ComfyUI 项目、其他视频模型、剧本到视频项目，以及每条资料实际借鉴和明确不照搬的内容。

## 文档状态

- 状态：Proposed / 待实现
- 研究日期：2026-08-21
- 适用分支：`codex/multi-scene-reference-images`
- 本文档不改变现有节点接口；实现阶段必须继续保持旧节点可加载、ComfyUI 列表语义可用，以及本地 llama.cpp 多模态输入可用。
