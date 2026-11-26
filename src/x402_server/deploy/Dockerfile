FROM python:3.12-slim

WORKDIR /app

# Copy only the zero-dependency x402 server, pricing core, and public read-only snapshots
COPY src/x402_server/server.py /app/src/x402_server/server.py
COPY src/prediction_scanner/pricing.py /app/src/prediction_scanner/pricing.py
COPY data/live_signals.json /app/data/live_signals.json
COPY data/ledger.json /app/data/ledger.json

ENV PYTHONUNBUFFERED=1 \
    ALPHA402_AGENT_ID=windleaf.ai \
    X402_HOST=0.0.0.0 \
    X402_PORT=8402 \
    X402_PAY_TO=0xa6BC9805C9D6Cec7C08554eDD479c4AB2Ad9bFF3

EXPOSE 8402

CMD ["python3", "src/x402_server/server.py"]
