# Alpha402 x402 v2 公网独立部署指南（零依赖、与本地钱包物理隔离）

为保护本地运行 `baw` 钱包会话的宿主机（如 OCI Always Free），公网 API **绝不在本地宿主机开放入站端口**，而是部署至独立免费 PaaS 平台（Render / Fly.io / Railway），实现 100% 物理隔离与自动 HTTPS。

## 方式 A：Render 免费层（推荐，2 分钟上线）
1. 将仓库推送至公开 GitHub（仅推送公开代码与脱敏配置，严禁包含 `configs/notify.local.json` 或任何本地会话凭证）。
2. 在 Render Dashboard 选择 **New -> Blueprint**，指向本仓库或直接新建 Web Service：
   - **Runtime**: Python 3
   - **Build Command**: 留空（零第三方依赖）
   - **Start Command**: `python3 src/x402_server/server.py`
   - **Health Check Path**: `/health`
   - **Environment Variables**:
     - `ALPHA402_AGENT_ID=windleaf.ai`
     - `X402_PAY_TO=0xa6BC9805C9D6Cec7C08554eDD479c4AB2Ad9bFF3`
     - `X402_FACILITATOR_URL=<公开 x402/B402 Facilitator URL>`（设置后自动切换为 `facilitator_http` 生产验签模式）
3. 部署完成后验证：
   ```bash
   curl -i https://<your-app>.onrender.com/health
   curl -i https://<your-app>.onrender.com/api/v1/prediction/endgame-signals
   ```
   预期返回 `HTTP 402 Payment Required` 与 Base64 `PAYMENT-REQUIRED` 头。

## 方式 B：Docker（Fly.io / Railway 通用）
```bash
docker build -f src/x402_server/deploy/Dockerfile -t alpha402-x402 .
docker run -p 8402:8402 \
  -e X402_FACILITATOR_URL=https://x402.org/facilitator \
  alpha402-x402
```
