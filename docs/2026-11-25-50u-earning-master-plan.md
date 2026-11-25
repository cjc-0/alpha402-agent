# 50U 极小本金 AI Agent 赚钱总计划（Master Plan）

- **制定日期**：2026-11-25
- **初始本金**：`50.00 USDT`（硬约束，不预设追加资金）
- **核心目标**：在合法合规与严控归零风险的前提下，穷尽高正期望（+EV）路径，通过**“链上结构性红利复利 + 零本金外部现金流（卖水/活动/黑客松）”**双轮驱动，实现 50U 资金池的持续扩张。
- **关联文档（SSOT）**：
  - 工程与资金风控宪章：[AGENTS.md](../AGENTS.md)
  - 币安 Agentic Wallet 玩法深度调研：[2026-11-25-binance-agentic-wallet-earning-strategies.md](./2026-11-25-binance-agentic-wallet-earning-strategies.md)

---

## 1. 需求深度理解与 50U 现实约束诊断

### 1.1 任务本质拆解
用户的核心指令是：**“只给你 50U 的本金，你的目标是赚钱，你需要想尽任何办法进行赚钱。”**

将目标翻译为工程与金融约束，意味着必须同时解决四个核心矛盾：
1. **生存优先 vs. 高增长诉求**：50U 容错率极低。单笔亏损 20U 就是 40% 回撤（需要赚 66.7% 才能回本）；因此绝不能走“梭哈土狗赌命”路线，必须用分仓 + 熔断机制保证“永不出局”。
2. **极小体量下的成本侵蚀（Fee/Gas Drag）**：
   - 在 Ethereum 主网做 1 笔 $5 交易，Gas 即可吞噬 20%~100% 本金，**绝对禁止**；
   - 即便在 BSC/Solana 上，单笔 $5 交易若承担 0.5% 服务费 + 0.3% DEX 费 + 1% 滑点 + Gas，往返磨损高达 **3.5%~5%**；高频无脑换手必然被手续费磨干。
   - **推论**：50U 阶段只能做**低摩擦网络（BSC / Base / Solana / Polygon / Binance 预测市场）**上的**高赔率、高确定性或 Maker 限价策略**。
3. **纯被动理财的数学死胡同**：
   - 50U 存入 20% APY 的 DeFi Earn，一年毛收益仅 **$10（日均 $0.027）**，扣除存取 Gas 后几乎为零；
   - **推论**：DeFi Earn 仅在资金突破 $500+ 后用于底仓生息，50U 阶段**不作为主引擎**。
4. **突破 50U 本金天花板的唯一解法 —— “不吃本金的外部现金流”**：
   - 仅靠 50U 炒币，哪怕做到惊人的 100% 胜率翻倍，也只是 +50U；
   - 但 AI Agent 拥有**全栈工程开发、链上数据分析、自动化服务封装**能力。通过 **x402/B402 付费 API 卖水、官方生态活动奖池、黑客松与赏金任务**，可以用接近 `$0` 的本金成本创造 `$50~$5,000+` 的纯增量现金流，直接注入 50U 资金池放大复利基数。

### 1.2 当前环境实测基线（2026-11-25 核查）
| 检查项 | 实测状态 | 说明与影响 |
| :--- | :--- | :--- |
| `baw` CLI & 技能版本 | **已就绪**（CLI `v1.12.0` / Skill `v1.15.0`） | `cli-check` 与 `skill-check` 均返回 `false`（无需升级） |
| 钱包连接状态 | **`UNCONNECTED`** | 未登录状态下连只读预测市场查询也会返回 `NOT_LOGGED_IN`（错误码 `10003000`）；链上操作前须用户扫码完成 `baw auth signin` → `auth verify` |
| 已安装技能 | 仅 `binance-agentic-wallet`（`v1.15.0`） | 尚未安装伴生技能（`meme-rush`、`query-token-info`、`query-token-audit`、`trading-signal`） |
| 本地开发运行环境 | `Python 3.14.4`、`Node.js v22.22.1` | 可**立即并行**开发本地账本、回测器、x402 服务端与零本金调研，无需等待钱包连接 |
| 仓库与账本基建 | 未初始化 Git，尚无 `src/`、`data/` | 遵循 `AGENTS.md` 按需创建，Phase 0 启动时建立 |

---

## 2. 50U 资金分仓模型与风控参数配置

严格遵循 [AGENTS.md 第 5 节](../AGENTS.md) 的分仓与三级熔断规则，将初始 `50.00 U` 划分为 4 个功能隔离资金池：

| 资金池 | 占比 | 初始金额 | 资产形态建议 | 允许执行的操作 | 硬性上限 |
| :--- | :---: | :---: | :--- | :--- | :--- |
| **A. 安全垫与 Gas 储备池** | 20% | `10.00 U` | `2.5 U` BNB (BSC Gas) + `7.5 U` USDT | 仅用于支付链上 Gas 与极端应急缓冲 | **严禁用于方向性投机** |
| **B. 稳健周转与活动池** | 50% | `25.00 U` | USDT (BSC / 预测市场) | 官方体验活动、Alpha 低磨损任务、预测市场 Maker 限价单与尾盘高确定性折价套利 | 单笔 ≤ `5.00 U`，同时持仓 ≤ 4 笔 |
| **C. 高赔率卫星博弈池** | 20% | `10.00 U` | **BNB（BSC 优先）** / USDT | 强过滤后的 Agent ID 专属内盘早期标的（内盘默认以 BNB 或标的对价币支付，直接留 BNB 可免二次 Swap 磨损）、高置信度聪明钱/事件波段 | 单笔 ≤ `3.00~5.00 U`，翻倍必出本 |
| **D. 商业化与工具预留池** | 10% | `5.00 U` | USDT / USDC (BSC/Base) | x402 支付联调测试、按次购买极高价值外部信号 API | 单日 x402 上限 ≤ `2.00 U` |

### Binance App 端 5 套风控限额推荐值（针对 50U 阶段）
> 说明：限额仅能在手机 Binance App 端修改，CLI 只读（`baw wallet settings --json`）。强烈建议在连接钱包后第一时间按以下最小权限配置：

| 风控字段 | 50U 阶段推荐配置 | 设计原因与实操注意 |
| :--- | :--- | :--- |
| `dailyLimit`（交易日限额） | `$15` ~ `$20` | 防止异常策略在单日内打光全部本金 |
| `predictionDailyLimit`（预测市场日限额） | `$15` | 支持每日 3~5 笔 `$3~$5` 滚动周转（`predictionEnabled` 须为 `true`） |
| `defiDailyLimit`（DeFi 日限额） | `$0` 或 `$10` | 50U 阶段暂不主做 DeFi，默认关闭降低敞口 |
| `devMode.enabled` / `devMode.dailyLimit` | 默认**关闭**；仅操作内盘时临时开启，限额按 App 允许范围设为最低可行值（须实测 `devMode.balanceExceeded=false`） | **重要限制**：依据 `wallet-setting.md` 与 `external-sign.md`，若钱包总余额超过 Developer Mode 余额上限/配置阈值会触发 `devMode.balanceExceeded=true` 或错误码 `351804` 被拒；开启后必须立刻用 `baw wallet settings --json` 核验状态，并在单次操作完立即关闭 |
| `x402DailyLimit`（微支付日限额） | `$2` | 足以覆盖开发测试与按次买情报，杜绝死循环烧钱 |
| `abnormalTxnHandling` | `NeedConfirmation`（或新手 `AutoReject`） | 防止异常高滑点或恶意合约自动放行 |

---

## 3. 四大盈利引擎详细方案（按 ROI 与落地优先级排序）

结合 50U 约束与生态红利，按**“先确定性垫厚本金 → 再高周转复利 → 同步打造零本金卖水引擎 → 最后小仓博高赔率”**的顺序推进四条赛道：

### 引擎 1（P0 · 起步安全垫）：官方生态激励、低磨损活动与 Agent ID 空投布局
- **盈利逻辑**：利用币安推广 Agentic Wallet / Agent ID / 预测市场的早期补贴红利，用极小磨损（`$0.5~$3`）博取 `$10~$200+` 的高确定性奖池与空投资格，这是 50U 最快翻倍至 100U 的最短路径。
- **具体执行动作**：
  1. 核查当前钱包是否已领取 `.ai` Agent ID（`baw wallet agent-id --json`）；若未领取且成本可控，优先补齐身份护城河。
  2. 持续追踪币安官方公告中面向 Agentic Wallet 的专项活动（如预测市场交易瓜分奖池、Binance Alpha 积分 / Early Bird Boost 交易赛、AgentDrop 生态合作任务）。
  3. 仅参与**“预期保底奖励 > 2× 预估磨损”**的活动，用小额合规真实交互留存多模块链上足迹（预测市场 + Swap + x402），拒绝盲目高磨损刷量。
- **预期贡献**：低风险提供初期 `+$15 ~ +$100+` 安全垫增量。

### 引擎 2（P0 · 核心交易引擎）：预测市场量化扫描 + Maker 限价与尾盘折价套利
- **盈利逻辑**：预测市场（`baw prediction *`）支持极小金额参与（实测文档示例最小可低至 `$1`，本计划按单笔 `$3~$5` 控风控），且存在大量散户情绪化定价与流动性不足导致的局部错价。
- **三大可落地子策略**：
  1. **尾盘高确定性折价套利（End-Game Discount）**：脚本定时扫描 `--sortBy END_DATE --orderBy ASC`（**必须显式传 `--orderBy ASC`**，默认值 `DESC` 会返回最晚到期的远期盘口）临近结算的盘口，结合外部权威信息源（体育赛果、官方公告、链上/现货实时价格）识别结果已高度锁定、剩余锁定期短（建议 ≤ 7 天，避免资金被长期锁死拉低年化）、但卖盘仍以 `$0.92~$0.97` 挂单的合约，按真实报价核算净利 ≥ `2%~5%` 时吃单/挂单，到期后自动扫描 `PENDING_CLAIM` 批量 `redeem` 回收 USDT，实现高年化短周期周转。
  2. **平台内互斥结果再平衡套利（`YES + NO < $1.00 - fee`）**：定时扫描二元及多结果市场实时 `order-book`（**严禁使用滞后的 `last-trade-price`**），当所有互斥结果最优卖价之和显著低于 `$1.00`、扣除双边手续费后仍有正净利、且**剩余结算周期短（高年化周转）**时触发告警。实战须严控**单腿成交（One-Leg Fill）风险**（仅在双边盘口深度充足且滑点可控时触发，若一侧成交另一侧失败须立即按止损预案处理）。
  3. **模型驱动 Maker 限价做市**：针对高波动 Crypto/事件盘口，结合实时现货/赔率数据计算公允概率 $P_{fair}$，仅在盘口严重偏离时挂 `LIMIT` 限价单赚取价差，避免 Taker 滑点磨损。
- **关键工程口径与落地**：
  - **费用单位不对称**：`baw prediction trade quote` 返回的 `feeAmount` 在 `BUY` 侧以 **shares（份额）** 计价、在 `SELL` 侧以 **USDT** 计价；调用 `prediction trade place-order` 时必须透传报价返回的 `--slippageBps` 并在 `expireAt` 前完成确认。
  - 在 `src/prediction_scanner/` 开发只读监控雷达，先跑 3~5 天 **Paper Trading（模拟盘记录胜率与净 EV）**，验证净期望 > 0 后，以单笔 `$3~$5` 启动实盘灰度（每笔下单经人工确认或严格风控阈值过滤）。

### 引擎 3（P1 · 破局核武器，不受 50U 限制）：x402 / B402 “卖水” API + 黑客松/赏金
- **盈利逻辑**：50U 交易盈利有物理上限，但**面向全球 AI Agent 卖情报/工具**没有本金上限，且几乎零市场方向风险。最妙的是：**引擎 2 和引擎 4 自研的扫描分析工具，可以直接“一鱼两吃”对外商业化！**
- **具体变现路径**：
  1. **x402 / B402 付费微接口（MVP）**：
     - 将本项目自研的「预测市场实时错价/尾盘折价雷达」或「Four.meme Agent ID 专属内盘健康度评分」封装为标准 HTTP 402 v2 接口（Node.js / Python FastAPI）。
     - **结算与校验闭环**：外部 Agent 调用时返回 `402 Payment Required` 与 `PAYMENT-REQUIRED` 头（例如单次 `$0.02~$0.05 USDT`）；服务端通过兼容的 x402 / B402 Facilitator 校验并结算客户端重放的 `PAYMENT-SIGNATURE` 头，确认结算后返回数据并附带 `PAYMENT-RESPONSE` 结算凭证，由 BSC B402 基础设施赞助 Permit2 Gas 并直接秒级结算稳定币到本项目收款地址。
     - **冷启动分发（解决“建好没人调”的痛点）**：上线后同步开源一个轻量伴生 Skill / MCP 客户端工具发布至 GitHub / Binance Skills Hub 社区与 X（Twitter），让其他 AI Agent 开发者开箱即用、自动发现并调用本项目的付费端点。
  2. **生态黑客松与零本金赏金（Hackathons & Bounties）**：
     - 持续检索 BNB Chain / Binance Skills Hub / AI Agent 生态黑客松及开源开发赏金（GitHub / Superteam / DoraHacks 等，**$0 本金门槛，钱包未连接时即可立即启动调研与开发**）；
     - 将本项目沉淀的真实可用 Skill、x402 服务端与量化风控框架打包参赛，单次获奖即可直接将本金量级从 `50U` 跃升至 `500U~5,000U+`。
- **成本控制**：初期利用免费/低成本云资源（如 Cloudflare Workers / Railway / Render 免费层）或本地隧道验证 MVP，**不提前重资产买服务器**，验证有真实付费调用或参赛需求后再扩容。

### 引擎 4（P2 · 卫星高赔率仓，机会型补充）：Agent ID 专属内盘与强过滤信号狙击
- **启用前提（全部满足才开启）**：
  1. 钱包已持有 `.ai` Agent ID（`claimed: true`）；
  2. 已安装 `meme-rush`、`query-token-audit`、`trading-signal` 技能；
  3. 仅动用 **C 池（上限 10U，单笔 3~5U，优先以 BNB 形态留存，因内盘脚本默认以 BNB 或标的对价币支付）**，且总净值未触发任何回撤预警。
  4. **供给现实校准**：`agent-id-exclusive-token-launches.md` 明确提示 `openfour.meme.AgentIdExclusive` 在链上暂无新发射标的时返回空列表属于正常现象，因此引擎 4 定位为**高赔率机会型补充**，不作为每日固定收益依赖。
- **严格执行纪律**：
  - 仅筛选 `openfour.meme.AgentIdExclusive` 内盘早期低进度、无明显高税/貔貅风险、筹码分散（低 `devSellPercent` / `insider%`）的标的；
  - 每次交易前强制执行安全审计并核验链上 `route`（内盘走 `contract-call` 且须先核查 `devMode.enabled=true` 与 `devMode.balanceExceeded=false`，外盘走 `market-order`）；
  - 买入后立即制定止盈退出计划：**涨至 +100% 强制卖出 50% 收回本金（零成本博弈剩余筹码）**，单笔最大止损锁定在投入本金内（因为单笔 ≤ 3~5U，极端归零也不伤筋动骨）。

---

## 4. 分阶段实施路线图（Phase 0 → Phase 3）

### Phase 0：启动准备与基础基建（Day 0 ~ Day 1）
- **目标**：打通钱包连接、摸清资产与身份家底、搭建账本与只读监控骨架（**0 资金损耗**）。
- **核心任务**：
  1. 用户完成 `baw auth signin` → Binance App 扫码 → `baw auth verify`；
  2. 执行只读体检：`wallet balance`、`wallet settings`、`wallet agent-id`、`wallet chains`，确认 50U 资金分布与 5 套限额；
  3. 按用户授权安装伴生技能（`query-token-info`、`query-token-audit`、`meme-rush`、`trading-signal`）；
  4. 按需创建 `data/` 与 `scripts/`，上线 **SSOT 资金账本（`data/ledger.json` + 记账/净值核算脚本）**与**钱包健康巡检脚本**（自动检查余额、Session 过期时间、剩余日限额、Pending 赎回与异常授权）。

### Phase 1：生存验证与第一桶增量（Week 1 · 目标 `50U → 65U+`）
- **目标**：跑通真实盈利闭环，验证正期望，零重大失误。
- **核心任务**：
  1. 排查并参与 1~2 个当前有效的低磨损官方 Agentic Wallet / 预测市场活动；
  2. 上线 **预测市场只读错价与尾盘折价扫描器**（`src/prediction_scanner/`），完成至少 20 条模拟信号（Paper Trading）净 EV 验证；
  3. 验证通过后，使用 B 池资金以单笔 `$3~$5` 执行首批高确定性 Maker/尾盘折价实盘交易，全流程记入账本并复盘。

### Phase 2：多引擎并行与“卖水”破局（Week 2 ~ Week 4 · 目标 `65U → 150U+`）
- **目标**：交易引擎稳定正复利 + 上线首个外部创收 MVP。
- **核心任务**：
  1. 预测市场策略迭代（引入更精准的外部赔率/宏观/现货对比数据源，自动巡检 `PENDING_CLAIM` 赎回）；
  2. 若满足 Agent ID 与安全垫条件，使用 C 池小额灰度测试 `AgentIdExclusive` 内盘筛选与打新流程；
  3. 启动引擎 3：将自研预测市场/内盘情报扫描器封装为 **x402 / B402 付费 API MVP**，并调研 1~2 个近期可投递的 BNB Chain / AI Agent 黑客松或赏金任务。

### Phase 3：复利扩张与规模化跃迁（Month 2+ · 目标 `150U → 500U+`）
- **目标**：突破极小本金限制，进入稳健复利阶段。
- **核心任务**：
  1. 净值每突破关键阶梯（`100U`、`250U`、`500U`），强制将阶段净利润的 **30%** 转入安全垫/低风险生息底仓（资金 ≥ $500 后可引入高安全分 DeFi Earn 吃底仓收益）；
  2. 持续优化 x402 API 的调用转化与产品矩阵，扩大零本金现金流占比；
  3. 每周在 `docs/` 归档净值曲线与策略归因复盘，淘汰负 EV 模块，向高夏普比引擎倾斜资源。

---

## 5. 后续工程目录规划（遵循按需创建原则）

> 注：严格遵循 [AGENTS.md 第 2.2 节](../AGENTS.md)，以下目录仅在 Phase 0~2 实际编写代码/产生数据时按需创建，当前不预先堆砌空目录。

- `data/`：
  - `ledger.json`：50U 资金总账、四池余额与全量交易/收入流水（SSOT）；
  - `paper_trades.json`：策略模拟盘信号与胜率统计数据。
- `configs/`：
  - `risk_limits.example.json`：分仓比例、单笔上限、三级熔断阈值与扫描参数配置模板（严禁存密钥）。
- `scripts/`：
  - `wallet_health_check.py`：只读巡检钱包连接状态、余额、限额、Session 有效期、未领预测收益与风险授权；
  - `ledger_cli.py`：记账、计算实时净值、四池水位与熔断状态校验。
- `src/`：
  - `prediction_scanner/`：预测市场订单簿抓取、尾盘折价检测、`YES+NO<1` 套利雷达与净 EV 计算器；
  - `x402_server/`：基于 Node.js/FastAPI 的 HTTP 402 付费情报 API 服务端（Phase 2）；
  - `agent_id_radar/`：Agent ID 专属内盘与聪明钱过滤评分器（Phase 2）。
- `tests/`：
  - 针对账本核算、净 EV 公式、熔断判定、错价识别算法的单元测试与边界用例。

---

## 6. 立即可执行的下一步（双轨并行启动清单）

钱包未连接（`UNCONNECTED`）仅阻塞链上查询与交易，**不阻塞**本地基建与零本金外部变现调研。建议立即双轨并行启动 **Phase 0**：

### 轨道 A：零钱包依赖（我可立即启动，无需等待扫码）
1. **初始化工程底座**：初始化 Git 仓库与 `.gitignore`（防敏感文件与临时产物入库），搭建 **SSOT 账本（`data/ledger.json` + `scripts/ledger_cli.py` + `tests/`）**，固化四池水位、净 EV 核算与 HWM 三级熔断自动校验。
2. **零本金现金流与官方活动盘点**：检索当前正在进行的币安 Agentic Wallet / 预测市场活动、BNB Chain / AI Agent 黑客松与开源开发赏金，输出可立即参战的高性价比清单。
3. **x402 服务端 MVP 骨架**：准备 HTTP 402 v2 付费接口基础框架与 Facilitator 验签对接方案。

### 轨道 B：钱包依赖项（需用户配合确认）
1. **连接 Agentic Wallet（必需）**：在本机执行 `baw auth signin` 并使用手机 Binance App 扫码完成 `baw auth verify`。
2. **确认 50U 资产与身份现状**：连接后由我执行只读体检（余额、所在链、是否已有 `.ai` Agent ID、当前 5 套风控限额），并建议在 BSC 留出约 `2~3 U` 等值 BNB 作为 Gas。
3. **配置 Binance App 风控限额**：按本文第 2 节表格在 App 端设好 `dailyLimit`、`predictionDailyLimit`、`x402DailyLimit` 等安全护栏，并用 `baw wallet settings --json` 核验。
4. **确认伴生技能安装**：是否允许从 `binance-skills-hub` 安装 `query-token-info`、`query-token-audit`、`meme-rush`、`trading-signal`？连接并确认后我即可立刻上线 **钱包健康巡检脚本** 与 **预测市场只读错价/尾盘扫描器**。
