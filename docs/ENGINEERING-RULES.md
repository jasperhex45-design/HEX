# HEX 工程规范、历史复盘与二/三阶影响推演（dev21）

> 本文把近期版本反复出现的 Bug、返工与部署事故收敛为**可执行的研发规范**与**自动化门禁**（[tools/preflight.py](../tools/preflight.py)）。

---

## 一、近期 Bug 与返工共性复盘（dev14 → dev20）

| 事故类型 | 具体表现 | 深层共因 | 对应的自动化/规则防线 |
|---|---|---|---|
| **1. 假性实测标记** | dev18 为 WorkBuddy 补档案时顺手写了 `verified: 'schema'`，未跑全量 pytest 就交付，直接挂掉 `test_only_claude_is_marked_verified` | 局部冒烟代替全量验证；未实测却标已核实 | 发版/交付前必跑全量 pytest；自声明工具统一标 `host_declared` |
| **2. 白名单正则越权与截胡** | `hosts.resolve()` 按字典顺序子串匹配，导致 `WorkBuddy Agent` 命中 `agent` 成 `generic-agent`；首轮 `intent.reply=delegate` 不核对引语就锁死会话，剥夺用户选择 | 用硬编码名单/关键词替代“能力协商+语义核验” | `hosts.py` 改为精确→最长别名匹配 + `ask_tool` 自声明 + `ask_turns==0` 反向防呆 |
| **3. 受限沙箱主目录崩溃** | Codex MCP 启动时裁剪 `USERPROFILE`/`HOME`，`store.py`/`backends.py` 裸调 `Path.home()` 抛 `RuntimeError` | 假设运行环境总是完整桌面 shell | `preflight.py` 强制扫描：**除 `store.py` 外禁止裸用 `Path.home()`**，一律走 `store._safe_home()` |
| **4. 多源码树与 SKILL 漂移** | 磁盘曾并存 10+ 个 `src-dev*` / `src-trial` 目录，客户端跑旧树或旧 SKILL；改 `SKILL.md` 后忘同步包内或三端目录 | 无单一正式入口与三端同步校验 | 本机仅留 `src-dev19` 单一源码树；`preflight.py --check-installed` 校验包内与三端哈希一致 |
| **5. 文档断言静默回归** | dev20 精简 `GUIDE.md` 或改 `hosts.py` note 时碰掉旧测试里的关键字子串 | 文案即契约但修改时未同步运行全套契约检查 | 文案改动后必跑全量 pytest，并用 `preflight.py` 检查版本与工具名契约 |
| **6. 纯聊天端超长提示词卡死** | 把 44KB `SKILL.md` 与多轮 JSON 协议塞给豆包，导致深度思考 30 分钟不出图 | 把面向“有 MCP 工具的强编程宿主”的协议直接喂给了无工具的聊天模型 | 提供专用的 `export_prompt.py`（严格 ≤2800 字、防多轮空转），由 `preflight.py` 守住字数上限 |

---

## 二、dev21 架构升级的二阶与三阶影响推演

### 1. 豆包全端口打通（`export_prompt.py` + `tools/mcp_http_bridge.py`）
- **一阶效果**：豆包网页/App 可贴 ≤2500 字极简提示词快节奏出图；支持 HTTP MCP 的桌面端或扣子 Coze 可通过本地端口连接同一套状态机。
- **二阶影响**：
  - 本地如果开放 HTTP MCP（尤其配置了 `--cors` 或非回环地址），暴露本机历史会话与参考图读取面。**缓解**：`mcp_http_bridge.py` 默认仅绑定 `127.0.0.1`，默认无 CORS，并提供 `--token` Bearer 鉴权。
  - 豆包聊天版“单轮快节奏”不会往 `D:\hex\data\sessions\` 落盘（除非走 HTTP MCP）。**缓解**：导出提示词里只继承 `D:\hex\data\aesthetic.json` 的用户审美规则，明确其定位是轻便前端。
- **三阶影响**：以后用户每修改一次 `D:\hex\data\aesthetic.json`，重新跑一次 `hexagent export-prompt --host doubao` 就能同步更新豆包智能体大脑，不需要手工改两套文案。

### 2. 审美知识源合一（`dissect.py` + `aesthetic.py`）
- **一阶效果**：用户在 `HEX_HOME/aesthetic.json` 里加 `playbook_overrides` 时，旧的 `aesthetic.menu()` / `card()` 实时生效，不再只读静态 `playbook.json`。
- **二阶影响**：原 `aesthetic.playbook()` 用了 `@functools.lru_cache`，切测试 `HEX_HOME` 时容易串缓存。**缓解**：改用 `(str(user_pack_path()), mtime_ns)` 做缓存键，兼顾性能与隔离正确性。
- **三阶影响**：用户审美演化只需维护 `HEX_HOME/aesthetic.json` 这唯一一份文件，彻底消除“到底改哪个 JSON 才管用”的心智负担。

### 3. `engine.py` 拆分（`engine_route.py` / `engine_inspect.py` / `engine_advice.py`）+ `SKILL.md` 瘦身
- **一阶效果**：`engine.py` 从 ~3195 行压到 < 2200 行，新功能不再往超级单体里堆；`SKILL.md` 从 44.6KB 减负至 ~7KB，大幅降低宿主上下文 Token 消耗与遗忘关键红线的概率。
- **二阶影响**：拆分模块后，如果有测试用 `monkeypatch.setattr(engine, '_preview', ...)`，子模块若直接 `from .engine import _preview` 会抓住旧函数引用导致 patch 失效。**缓解**：三个子模块统一通过函数内 `_eng().<symbol>` 动态访问 `engine` 命名空间，已验证 100% 兼容 monkeypatch 且零循环导入。
- **三阶影响**：未来继续淘汰 `HEX_LOOP=0` / `HEX_HARNESS=0` 历史模式时，只需清理对应模块分支，主调度与协议层解耦清晰。

---

## 三、六条硬性工程规则（后续任何修改必须遵守）

1. **单一源码真相**：所有改动只落在正式源码目录，禁止平铺复制多个 `src-dev*` 平行副本；上线后用 `preflight.py --check-installed` 确认三端同步。
2. **静态安全边界不可破**：`hexagent/*.py` 保持零网络/零子进程依赖（HTTP 服务等联网/进程能力必须放 `tools/`），且非 `store.py` 禁止裸写 `Path.home()`。
3. **Python 3.10 语法基线**：所有 `hexagent/*.py` 与 `tools/*.py` 必须通过 `ast.parse(..., feature_version=(3, 10))`。
4. **先通过 `preflight.py` 再全量 pytest**：每次修改结束后依次执行：
   - `D:\hex\venv\Scripts\python.exe tools/preflight.py --check-installed`
   - `D:\hex\pytest-venv-dev11\Scripts\python.exe -m pytest -q`（必须全部通过，不能只跑单文件）
   - 真实 `D:\hex\venv\Scripts\python.exe` CLI / MCP 冒烟。
5. **审美与文案单源维护**：审美规则只改 `default_aesthetic.json` / `HEX_HOME/aesthetic.json`；`SKILL.md` 改完立即同步 `hexagent/SKILL.md` 与各端技能目录，长篇历史说明只放 `docs/`。
6. **真机交互与代码单测分开记账**：pytest 全绿只证明软件逻辑与协议契约通过，不代替真实客户端 UI 弹卡与视觉审美验收。
7. **发版顺序优先 Windows**：后续版本更新默认先编译并发布 Windows x64 包，待确认或有需要时再补发 macOS 双架构包（不强行每次三端同时等）。
8. **外部借鉴原创表达红线**：借鉴 `CC BY-NC 4.0` 等第三方方法论思路时，**严禁复制原文段落、导演卡或风格卡原表**，全部转为 HEX 原创实现与数据模型（如 dev22 的三支柱升级：审美分流与闭源去偏、参考物理尺寸/dHash 质检、五分法归因与结构化风格卡）。

---

## 三、dev21 → dev23 返工与审美跑偏共性复盘（2026-11-26）

| 共同根因 | 典型返工表现 | 沉淀后的硬防线（规则 / 自动化 / Skill） |
|---|---|---|
| **1. 按文字标签盲猜审美，丢掉“0.5 秒视觉钩子”** | 按“清透/权威杂志”盲找参考，先撞粗粝街头纪实、再撞北欧性冷淡白开水 Lookbook，出图技术分高但平淡无趣 | `visual_grammar.json` 新增 `hook_gate_law`（强制要求强色场/明暗压迫、反常识概念、戏剧悬念或锋利几何）；`SKILL.md` 与 `AGENTS.md` 规定找新方向先对齐本机锚板高张力基因并出小样让用户挑，对味再深拆与双采 |
| **2. 规则只写一处，新旧条款互相打架** | `taste.json` 已切 `MOSS + Krea 2` 双采，但 `SKILL.md` 仍写旧的 `Qwen 2.1 + MOSS`；已立“不盯镜头”，但 `craft.json`/`visual_grammar.json` 仍留“直视”和反向触发词“不看镜头” | 全面清理冲突条款；`tools/preflight.py` 新增第 7 项自动门禁（检测 `SKILL.md` 渲染路线漂移与 `craft.json` 反向触发否定词） |
| **3. 把单测通过或文字写好当成真正落地（假闭环）** | 11-21 程序测试 1053 全绿但真机三连翻车；提示词写“不看镜头/不露齿笑”被模型反向触发 | 审美招式必须经 **MOSS + Krea 2 双采** 异题材实测看图反证；人像视线/表情一律写正面具体动作状态，禁靠否定词 |
| **4. 核心大改动先自冲完才补独立审查** | `discovery.py` 首版自测全绿，经 Codex 只读审查才挖出 12 项边界漏洞（`won="false"` 误转正、硬编码避雷词、截断计数等） | `AGENTS.md` 固化：核心逻辑或新模块改动交付前必经 Codex `--sandbox read-only` 独立审查并全量补齐反例测试 |

---

## 四、审美学习专项复盘与四步防返工 SOP（2026-11-26）

针对本轮审美学习中出现的四类反复返工（① `candid_pose_bank` 只写 JSON 未接通 `craft.py` 变成死知识；② 按文字标签盲找参考跳过用户过目连翻两轮；③ 单模验真充数 + `SKILL.md`/`craft.json` 新旧规则打架与否定词反向触发；④ 外部采集缺少安全过滤与边界锁校验），固化为不可跳过的四步机制：

1. **视觉对焦先于入库与出图**：扩充新视觉方向前，先对齐本机锚板高张力基因，快速出 4–6 张缩略图小样让用户 3 秒挑方向；未经用户过目不入正式灵感池、不跑大图。
2. **安全与红线硬筛**：开源姿势/构图项目严格只取 `general / SFW` 子集（零敏感内容）；外网参考必亲眼看原图、过 `hook_gate_law`（0.5 秒视觉钩子）与用户全量动态 `avoid` 红线。
3. **双采验真 + 正向描写**：实拍招式异题材验真统一走本机 `MOSS + Krea 2` 双采（`moss_krea2`）；提示词严禁用“不看镜头/不露齿笑”等否定词，只写正向具体视线与微动作。
4. **消费链路机械守卫**：新增任何审美知识字段必须由 `tools/preflight.py` 第 7 项与 `tests/test_aesthetic_learning_guards.py` 验证「运行时真能吐出 + 退回卡不复活 + 双采默认不漂移」，并经 Codex 只读审查后再合入。
