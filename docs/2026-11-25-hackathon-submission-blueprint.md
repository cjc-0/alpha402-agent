# 战役 B：BNB Chain & Binance Wallet Agent ID Hackathon 冲刺蓝图

- **截止时间**：`2026-12-09 08:00 UTC`（距今 14 天）
- **奖池规模**：**`60,000 USDC`**（创新奖 `29,000 USDC` / 生态先锋奖 `29,000 USDC` / 社区推广奖 `2,000 USDC`）
- **参赛作品名**：**`Alpha402`**（由 `windleaf.ai` 发起）

---

## 1. 对齐评委打分维度的核心设计
| 评分维度 | 权重 / 硬门槛 | Alpha402 对应实现 |
| :--- | :---: | :--- |
| **BNB Chain 开源验证合约** | 必需 | [Alpha402AgentPass.sol](../src/contracts/Alpha402AgentPass.sol)（零资金托管、无 `payable`/`selfdestruct`/`delegatecall`、通过静态安全测试） |
| **Agent ID 应用深度** | 30% | 合约层强制 `.ai` 后缀注册 + 链上声誉打卡 + 预测市场 Net EV 信号哈希存证；应用层结合 `baw` CLI 与 `windleaf.ai` 实盘运行 |
| **实用性与可行性** | 25% | 完整可运行的预测市场 +EV 扫描器 + x402 v2 按次付费 API（`$0.02/次`）+ 伴生 Node Skill，已通过跨进程端到端联调测试 |
| **30+ 独立 Agent ID 交互** | 创新奖硬门槛 | 通过「开源免费 `.ai` Agent Pass 链上注册 + 免费领取首次预测市场 +EV 信号查询额度」在 X / BNB Chain 社区有机推广，吸引 30+ 真实 `.ai` 持有者链上 `registerAgent` 与 `checkIn` |

---

## 2. 上链部署与 BscScan 验证执行清单
1. **Gas 准备（需助手协助一次）**：往 BSC 地址 `0xa6BC9805C9D6Cec7C08554eDD479c4AB2Ad9bFF3` 补约 `0.005 BNB`（约 `$2.70`），覆盖合约部署（约 `~$0.30`）与后续信号存证交互。
2. **编译与部署**：使用 Solidity `0.8.24`（Optimizer `200` runs, EVM `cancun`/`shanghai`）编译 `src/contracts/Alpha402AgentPass.sol` 并部署至 BNB Smart Chain 主网 (`chainId=56`)。
3. **BscScan 开源验证**：上传单文件标准源码（无外部 import，1 分钟即可 100% 验证通过）。
4. **公网演示端点**：将 `src/x402_server/server.py` 部署至免费层（Cloudflare Workers / Render / Railway）并绑定 `windleaf.ai` 收款地址，附带公开 GitHub 仓库与 90 秒 Demo 演示。
