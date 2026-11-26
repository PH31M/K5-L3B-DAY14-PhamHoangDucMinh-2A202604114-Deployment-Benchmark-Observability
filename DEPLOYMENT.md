# Deployment Information

> Agent Part 6 (`06-lab-complete/`) deploy lên cloud với Redis riêng và API key đặt bằng biến môi trường của nền tảng.

## Public URL

https://agent-production-dc03cd8e.up.railway.app

## Platform

Railway (project `day14-agent`, environment `production`: service `agent` build từ Dockerfile + service `Redis`)

Config: [`06-lab-complete/railway.toml`](06-lab-complete/railway.toml) (builder `DOCKERFILE`, `healthcheckPath = "/health"`). Bản Render: [`06-lab-complete/render.yaml`](06-lab-complete/render.yaml).

## Test Commands

Đặt biến trước khi chạy (không ghi key thật vào file):

```bash
export BASE=https://agent-production-dc03cd8e.up.railway.app
export AGENT_API_KEY=<key đã đặt trên nền tảng>
```

### 4 lệnh tự kiểm (CP6)

```bash
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"     # 200
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"      # 200
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"question":"Hello"}'   # 401
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'   # 200
```

Kết quả:

```text
200
200
401
200
```

### Health Check

```bash
curl $BASE/health
# Expected: {"status":"ok"}
curl $BASE/ready
# Expected: {"status":"ready","redis":"ok"}
```

Kết quả thật:

```text
$ curl $BASE/health
{"status":"ok"}
$ curl $BASE/ready
{"status":"ready","redis":"ok"}
$ curl -X POST $BASE/ask -H "X-API-Key: ***" -H 'Content-Type: application/json' -d '{"user_id":"test","question":"What is deployment?"}'
{"question":"What is deployment?","answer":"Deployment là quá trình đưa code từ máy bạn lên server để người khác dùng được."}
```

### API Test (with authentication)

```bash
curl -X POST $BASE/ask \
  -H "X-API-Key: $AGENT_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"user_id": "test", "question": "Hello"}'
```

### Rate limit (10 req/phút)

```bash
for i in $(seq 1 12); do
  curl -sS -o /dev/null -w '%{http_code} ' -X POST "$BASE/ask" \
    -H "X-API-Key: $AGENT_API_KEY" -H 'Content-Type: application/json' -d '{"question":"test"}'
done; echo   # 10 lần 200, sau đó 429
```

Kết quả thật (vòng lặp chạy 11 request, ngay sau 2 request test ở trên trong cùng cửa sổ 60 s; giới hạn 10/phút nên request thứ 11 trở đi bị 429):

```text
200 200 200 200 200 200 200 200 429 429 429
```

### Script chấm với URL public

```bash
cd 06-lab-complete && python check_production_ready.py --public-url "$BASE"
```

```text
✅ Public URL: GET https://agent-production-dc03cd8e.up.railway.app/health → 200
```

## Environment Variables Set

Đặt trên dashboard / CLI của nền tảng, **không** ghi trong code hay repo:

| Biến | Giá trị | Ghi chú |
|---|---|---|
| `AGENT_API_KEY` | (secret) | Sinh bằng `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `REDIS_URL` | (tham chiếu tới Redis của nền tảng) | Railway: `${{Redis.REDIS_URL}}`; Render: `fromService` trong `render.yaml` |
| `ENVIRONMENT` | `production` | |
| `RATE_LIMIT_PER_MINUTE` | `10` | |
| `DAILY_BUDGET_USD` | `1.0` | |
| `LOG_LEVEL` | `INFO` | |
| `PORT` | do nền tảng tự cấp | CMD trong Dockerfile dùng `${PORT:-8000}` |

## Screenshots

- [Deployment dashboard](screenshots/dashboard.png)
- [Service running](screenshots/running.png)
- [Test results](screenshots/test.png)
