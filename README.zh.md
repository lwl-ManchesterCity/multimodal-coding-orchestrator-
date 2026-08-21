# 多模态 ↔ 编码 Agent 编排器

一个可复用、框架无关的 skill 包，用于协调**一个视觉 agent（*perceiver*，感知者）**和**一个纯文本编码 agent（*coder*，编码者）**。

coder 是**主生产力**。perceiver 只做两件事：提供 coder 所缺的"眼睛"，以及在结果渲染出来后当**视觉验收裁判**。

---

## 要解决的问题

强的编码模型看不见图。视觉模型看得见图但编码能力平庸。强行让一个 agent 身兼两职，既浪费 coder 的长处，也稀释 perceiver 的专注。所以：拆开角色，用**文本契约**把两者连起来。

## 一句话概括核心思想

> 文本是两者唯一的共同语言。perceiver 把视觉输入转成*结构化文本契约*；coder 干所有真正的编码活；然后 perceiver 重新读渲染结果，把视觉差异再转回文本反馈。两个 agent 永远不需要理解对方的模态——只需要理解 schema。

## 架构

```
  截图 / 设计稿 / 报错图
              │
              ▼
      ┌──────────────┐
      │   perceiver   │  (视觉)  ──►  perception.json   (结构化契约)
      └──────────────┘
                                          │
                                          ▼
      ┌──────────────┐          perception + 需求
      │     coder     │  (文本)  ──►  写 / 修代码
      └──────────────┘
              │
              ▼  运行应用 → 截图
      ┌──────────────┐
      │   perceiver   │  (视觉，当裁判) ──►  feedback.json (视觉差异)
      └──────────────┘
              │
              ▼
      ┌──────────────┐
      │     coder     │  只修 feedback 里列出的问题
      └──────────────┘
              │
        循环直到 verdict == "pass"（或达到最大迭代次数）
```

**分工 / 谁说了算**

| 关注点 | 裁判 |
|---|---|
| 视觉正确性（布局、颜色、间距、像素） | **perceiver** |
| 代码 / 逻辑正确性（类型、测试、行为） | **coder** |

两个 agent 不越界：coder 从不看图；perceiver 从不写代码。

## 目录结构

```
multimodal-coding-orchestrator/
├── SKILL.md                          # 编排工作流（"skill" 本体）
├── agents/
│   ├── perceiver.md                  # 视觉 agent 定义
│   └── coder.md                      # 纯文本编码 agent 定义
├── schemas/
│   ├── perception.schema.json        # perceiver → coder 契约
│   └── feedback.schema.json          # perceiver(裁判) → coder 契约
├── scripts/
│   └── perceive.py                   # 确定性胶水：capture / diff / validate
├── examples/
│   └── demo.py                       # 可运行的端到端闭环演示
└── LICENSE
```

## 契约（整个方案的核心）

两个 JSON schema。一切挂在这上面。

1. **`perception.schema.json`** —— perceiver 看完图后的输出：自然语言 `summary`、推断出的 `intent`、`elements` 列表（含 `bbox`、`color`、`text`、`a11y`…）、`layout`，以及一个 `occludedOrAmbiguous` 列表，专门放"看不清/不确定"的部分。

2. **`feedback.schema.json`** —— perceiver 当验收裁判时的输出：`verdict`（`pass`/`fix`/`blocked`）和 `issues` 列表，每个 issue 都带具体的 `expected` vs `actual` 和可执行的 `fix`，外加 `positiveNotes`，让 coder 别过度修改。

coder 从头到尾不碰图——它只读这两个 JSON 对象。这就是让协作"受约束"（而非"两个模型礼貌地希望彼此理解"）的原因。

## 安装

**作为 Claude Code 的 skill**

```bash
# skill（工作流 + schema + 脚本）
cp -R . ~/.claude/skills/multimodal-coding-orchestrator
# agents（perceiver + coder）
cp agents/perceiver.md ~/.claude/agents/perceiver.md
cp agents/coder.md     ~/.claude/agents/coder.md
```

然后在任意项目里调用 `/multimodal-coding-orchestrator`（或直接描述一个"图转代码"的任务），确保 `perceiver` 跑在视觉模型上、`coder` 跑在你最强的编码模型上。

**作为其他框架（Agent SDK、LangGraph、CrewAI…）的参考**

`schemas/` + `SKILL.md` 里的工作流是框架无关的。把 `perceiver` 和 `coder` 接成两个节点/agent，让它们只通过这两个 JSON 对象交换数据，按下面的循环做确定性路由。

## 用法

丢一张你想复刻的 UI 截图（或一张想修复的坏 UI 截图），配一句文字描述，跑这个循环：

```
perceive (图 → perception.json)
   → code   (perception + 需求 → 代码)
   → run    (构建/启动 → 截图)
   → verify (截图 → feedback.json)
   → fix    (feedback → 代码)
   → …      (重复直到 pass)
```

### 辅助脚本

`scripts/perceive.py` 处理那些"用代码做比让模型做更好"的确定性步骤：

```bash
# 给运行中的应用截屏（macOS / Linux / Windows）
python3 scripts/perceive.py capture --out shot.png

# 找出 expected 与 actual 之间的变化区域（让裁判只重读变化的部分）
python3 scripts/perceive.py diff --expected a.png --actual b.png --out diff.json

# 强制契约——拒绝格式错误的 perceiver 输出
python3 scripts/perceive.py validate --schema schemas/feedback.schema.json --data feedback.json
```

`diff` 需要 `pillow` + `numpy`；`validate` 需要 `jsonschema`。安装：`pip install pillow numpy jsonschema`。

### 端到端演示

`examples/demo.py` 跑通完整的 perceive → code → render → verify → fix 闭环：

```bash
export ANTHROPIC_API_KEY=...
python3 examples/demo.py              # 自动生成一张示例 UI 图，构建 HTML
python3 examples/demo.py --input ui.png   # 用你自己的截图
python3 examples/demo.py --mock       # 无 API key，离线演练循环逻辑
```

## 为什么这样能成

prompt 是*请求*（"请好好沟通"）；schema 是*规则*。当 perceiver 的输出必须通过 `perception.schema.json` 校验、否则被拒绝时，格式漂移——异构多 agent 系统的头号失败模式——就从一个"希望"，变成了一条硬错误。

## 许可证

MIT —— 见 [LICENSE](LICENSE)。随便用、fork、上线。欢迎贡献。
