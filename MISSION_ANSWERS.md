# Day 14 Lab — Mission Answers

> Mọi output bên dưới là output thật khi chạy trên máy (macOS, Apple M5, Docker 29.9.2, Python 3.11.18), ngày 2026-11-26.

---

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns trong `01-localhost-vs-production/develop/app.py`

1. **Hardcode secret** (dòng 17–18): `OPENAI_API_KEY = "sk-hardcoded-..."` và `DATABASE_URL` chứa mật khẩu `password123`. Push lên GitHub là lộ ngay, và nằm vĩnh viễn trong lịch sử git.
2. **Log ra secret** (dòng 34): `print(f"[DEBUG] Using key: {OPENAI_API_KEY}")`. Khi chạy thử, key xuất hiện thật trong log (xem 1.2). Ai đọc được log (hệ thống log tập trung, đồng nghiệp…) đều lấy được key.
3. **Dùng `print()` thay vì logging có cấu trúc** (dòng 33–38): không có level, timestamp, không parse được bằng log aggregator, không tắt được debug ở production.
4. **Config cứng, không có config management** (dòng 21–22): `DEBUG = True`, `MAX_TOKENS = 500` ghi thẳng trong code. Muốn đổi phải sửa code và deploy lại.
5. **Không có health check** (dòng 42–43): `GET /health` trả 404 (xem 1.2). Platform không biết agent còn sống để restart hay route traffic.
6. **Bind `localhost`** (dòng 51): `host="localhost"` chỉ nhận kết nối từ chính máy đó. Chạy trong container thì bên ngoài không gọi vào được, phải dùng `0.0.0.0`.
7. **Port cứng** (dòng 52): `port=8000`, không đọc biến `PORT` mà Railway/Render inject.
8. **`reload=True` ở production** (dòng 53): bật file watcher (log có `Started reloader process ... using WatchFiles`), tốn tài nguyên và có thể tự restart khi file thay đổi.
9. **Không xử lý shutdown / không có readiness**: không có lifespan để dọn dẹp, không có `/ready` để load balancer biết khi nào ngừng gửi request.

### Exercise 1.2: Chạy bản develop

```text
$ curl -i -X POST "http://localhost:8000/ask?question=Hello"
HTTP/1.1 200 OK
server: uvicorn
content-type: application/json

{"answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}

$ curl -o /dev/null -w "%{http_code}" http://localhost:8000/health
404
```

Log của server, cho thấy secret bị in ra:

```text
INFO:     Started reloader process [62456] using WatchFiles
Starting agent on localhost:8000...
[DEBUG] Got question: Hello
[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this
[DEBUG] Response: Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận.
INFO:     127.0.0.1:58218 - "GET /health HTTP/1.1" 404 Not Found
```

**Kết luận:** nó chạy, nhưng chưa production-ready: lộ secret, không health check, chỉ nghe localhost.

### Exercise 1.3: So sánh với bản production

Chạy bản production (`cp .env.example .env && python app.py`):

```text
$ curl -X POST localhost:8000/ask -H 'Content-Type: application/json' -d '{"question":"Hello"}'
{"question":"Hello","answer":"Đây là câu trả lời từ AI agent (mock)...","model":"gpt-4o-mini"}
$ curl localhost:8000/health
{"status":"ok","uptime_seconds":4.0,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T15:23:14.940549+00:00"}
$ curl localhost:8000/ready
{"ready":true}
# kill -TERM → log: "Shutting down ... Application shutdown complete ... Finished server process"
```

| Feature | Basic (develop) | Advanced (production) | Tại sao quan trọng? |
|---------|-----------------|-----------------------|---------------------|
| Config | Hardcode trong code (`OPENAI_API_KEY`, `DEBUG`, port) | Đọc từ env qua `config.py` (`Settings` + `os.getenv`), có `validate()` fail-fast khi thiếu `AGENT_API_KEY` ở production | Cùng một image chạy được ở dev/staging/prod chỉ bằng cách đổi env; secret không nằm trong git |
| Secrets | Ghi thẳng trong code và in ra log | Lấy từ env, không log secret (chỉ log `question_length`) | Lộ key là mất tiền, bị lạm dụng; secret trong git history không xoá được |
| Health check | Không có (`/health` → 404) | `/health` (liveness, có uptime/version) + `/ready` (readiness) | Platform dùng `/health` để restart container chết, load balancer dùng `/ready` để không gửi traffic vào instance chưa sẵn sàng |
| Logging | `print()` | Logging có level, format JSON | Log JSON parse được bằng Loki/Datadog, lọc theo field, gắn request_id |
| Shutdown | Đột ngột, không cleanup | Lifespan: `is_ready=False` rồi dọn dẹp; uvicorn chờ request đang chạy | Deploy/scale-down không cắt ngang request của user |
| Host / Port | `localhost:8000` cố định | `0.0.0.0` + `PORT` từ env | Chạy được trong container và trên cloud (platform cấp PORT) |
| Reload / Debug | `reload=True` luôn bật | `reload` chỉ bật khi `DEBUG=true` | Không tốn tài nguyên và không tự restart ở production |
| CORS | Không cấu hình | `ALLOWED_ORIGINS` từ env | Chỉ frontend được phép mới gọi được API từ browser |

**Một lỗi tìm thấy khi chạy bản production:** log JSON không hiện ra (log chỉ có `WARNING:root:OPENAI_API_KEY not set` theo format mặc định). Nguyên nhân: `config.py` gọi `logging.warning()` trong `validate()` lúc import, **trước** `logging.basicConfig(...)` trong `app.py`. Lời gọi đó tự cấu hình root logger với format mặc định và level WARNING, nên `basicConfig` sau đó không có tác dụng, và mọi log INFO dạng JSON bị nuốt. Bài học: cấu hình logging phải chạy trước mọi lời gọi log (hoặc dùng `basicConfig(force=True)`). Ở Part 6 tôi gắn handler JSON trực tiếp vào logger `agent` để tránh lỗi này.

---

## Part 2: Docker

### Exercise 2.1: Dockerfile cơ bản (`02-docker/develop/Dockerfile`)

1. **Base image:** `python:3.11`, bản Python đầy đủ (Debian + build tools), ~1 GB.
2. **Working directory:** `/app` (`WORKDIR /app`). Mọi lệnh `COPY`/`RUN`/`CMD` sau đó chạy trong thư mục này.
3. **Tại sao COPY requirements.txt trước:** Docker cache theo từng layer. Nếu `requirements.txt` không đổi thì layer `pip install` được dùng lại từ cache; chỉ sửa `app.py` thì chỉ layer `COPY app.py` build lại, nhanh hơn nhiều. Nếu `COPY . .` trước thì mọi thay đổi code đều làm mất cache và phải cài lại toàn bộ dependencies.
4. **CMD vs ENTRYPOINT:** `ENTRYPOINT` là lệnh chính cố định của container. `CMD` là lệnh/tham số mặc định, bị ghi đè khi `docker run <image> <lệnh khác>`. Khi dùng cả hai, `CMD` thành tham số mặc định cho `ENTRYPOINT`. Image này dùng `CMD ["python", "app.py"]` (exec form), nên Python là PID 1 và nhận SIGTERM trực tiếp.

### Exercise 2.2: Build và run

```text
$ docker build -f 02-docker/develop/Dockerfile -t my-agent:develop .
$ docker run -p 8000:8000 my-agent:develop
$ curl -i -X POST "http://localhost:8000/ask?question=What%20is%20Docker%3F"
HTTP/1.1 200 OK
server: uvicorn
content-type: application/json

{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}
```

### Exercise 2.3: Multi-stage build (`02-docker/production/Dockerfile`)

- **Stage 1 (builder):** `python:3.11-slim` + cài `gcc`, `libpq-dev` (build tool để compile package có C extension), rồi `pip install --user -r requirements.txt` vào `/root/.local`. Stage này không được deploy.
- **Stage 2 (runtime):** `python:3.11-slim` sạch, tạo user non-root `appuser`, chỉ `COPY --from=builder /root/.local` (package đã cài) + `main.py` + `utils/`. Có `HEALTHCHECK`, chạy uvicorn 2 worker.
- **Tại sao nhỏ hơn:** image cuối chỉ chứa runtime. Không có gcc, header, apt cache, pip cache, và base là `slim` thay vì bản full (bản full có sẵn compiler và rất nhiều thư viện hệ thống).

```text
$ docker images my-agent
IMAGE               ID             DISK USAGE   CONTENT SIZE
my-agent:advanced   6db35cece246        265MB         57.5MB
my-agent:develop    b3c709009731       1.67GB          415MB

$ docker image inspect -f '{{.RepoTags}} {{.Size}}' my-agent:develop my-agent:advanced
[my-agent:develop] 1672157301
[my-agent:advanced] 265493192
```

- Develop: **1672 MB** (1 672 157 301 bytes)
- Production: **265 MB** (265 493 192 bytes)
- Chênh lệch: **giảm 84.1 %** ((1672.2 − 265.5) / 1672.2), tức nhỏ hơn ~6.3 lần.

### Exercise 2.4: Docker Compose stack (`02-docker/production/docker-compose.yml`)

```text
                 ┌────────────────────────────────────────────── network "internal" (bridge) ─┐
 Client ──:80──▶ │  nginx (nginx:alpine)  ──proxy_pass http://agent_backend──▶  agent:8000    │
                 │  - rate limit 10r/s/IP                                      (FastAPI,      │
                 │  - security headers                                          2 workers,    │
                 │                                                              không publish │
                 │                                                              port)         │
                 │                                       ┌──────────────────────┴──────┐     │
                 │                                       ▼                             ▼     │
                 │                          redis:6379 (redis:7-alpine)    qdrant:6333 (vector DB) │
                 └────────────────────────────────────────────────────────────────────────────┘
```

- **Services được start:** `agent`, `redis`, `qdrant`, `nginx` (4 service).
- **Giao tiếp:** tất cả nằm chung network bridge `internal` và gọi nhau qua DNS theo tên service (`redis://redis:6379/0`, `http://qdrant:6333`, `server agent:8000`). Chỉ Nginx publish port ra host (80/443); agent không publish port nên bên ngoài phải đi qua Nginx. `depends_on` + `condition: service_healthy` bảo đảm Redis và Qdrant healthy trước khi agent start.

```text
$ docker compose -p k5-day14-docker up -d --build
$ docker compose -p k5-day14-docker ps
SERVICE   IMAGE                   STATUS                    PORTS
agent     k5-day14-docker-agent   Up 8 seconds (healthy)    8000/tcp
nginx     nginx:alpine            Up 8 seconds              0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp
qdrant    qdrant/qdrant:v1.9.0    Up 18 seconds (healthy)   6333-6334/tcp
redis     redis:7-alpine          Up 18 seconds (healthy)   6379/tcp

$ curl -i http://localhost/health
HTTP/1.1 200 OK
Server: nginx
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
{"status":"ok","uptime_seconds":7.7,"version":"2.0.0","timestamp":"2026-11-26T15:25:48.963255"}

$ curl -i -X POST http://localhost/ask -H 'Content-Type: application/json' -d '{"question":"Explain microservices"}'
HTTP/1.1 200 OK
Server: nginx
{"answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}
```

Header `Server: nginx` và các security header chứng tỏ request đã đi qua Nginx rồi mới tới agent.

---

## Part 3: Cloud Deployment

> Theo CHECKPOINTS CP6, lớp K5 deploy chính agent Part 6 (`06-lab-complete/`).

### Exercise 3.1 / 3.2: Deploy (nền tảng chính)

- **Nền tảng:** Railway (project `day14-agent`: service `agent` build từ `06-lab-complete/Dockerfile` theo `railway.toml` + service `Redis`; `REDIS_URL=${{Redis.REDIS_URL}}` trỏ vào mạng nội bộ `redis.railway.internal`)
- **URL:** https://agent-production-dc03cd8e.up.railway.app
- **4 lệnh tự kiểm (CP6):** `/health` → 200, `/ready` → 200, `/ask` không key → 401, `/ask` có key → 200
- `check_production_ready.py --public-url`: ✅ `GET /health → 200`
- `AGENT_API_KEY` sinh ngẫu nhiên và chỉ đặt trong Variables của service trên Railway, không ghi vào code/repo
- Screenshot: [dashboard](screenshots/dashboard.png) (project có `agent` + `Redis` đều Online) · [running](screenshots/running.png) (deployment ACTIVE, "Deployment successful") · [test](screenshots/test.png) (4 lệnh CP6 → 200 / 200 / 401 / 200)
- Chi tiết lệnh test, biến môi trường và ảnh chụp: [DEPLOYMENT.md](DEPLOYMENT.md)

### Nền tảng còn lại: so sánh `railway.toml` với `render.yaml`

So sánh hai file tôi viết trong `06-lab-complete/` (và đối chiếu với bản mẫu trong `03-cloud-deployment/`):

| Khía cạnh | `railway.toml` | `render.yaml` | Vì sao khác |
|---|---|---|---|
| Phạm vi | Cấu hình **một service** (build + deploy). Redis và biến môi trường tạo riêng trên dashboard/CLI | **Blueprint** mô tả cả hạ tầng: web service + Redis (`keyvalue`) + env vars, liên kết bằng `fromService` | Railway coi project là tập service gắn qua UI/CLI; Render theo hướng Infrastructure-as-Code, một file dựng cả stack |
| Định dạng | TOML, bảng `[build]` / `[deploy]` | YAML, danh sách `services:` | Quy ước riêng của từng nền tảng |
| Build | `builder = "DOCKERFILE"` (bản mẫu 03 dùng `NIXPACKS` tự detect Python + `startCommand`) | `runtime: docker` + `dockerfilePath`, `rootDir: 06-lab-complete` (bản mẫu 03 dùng `runtime: python` + `buildCommand`/`startCommand`) | Dùng Dockerfile thì cả hai chạy đúng image đã test local; `rootDir` cần vì repo chứa nhiều bài, Render build từ gốc repo GitHub, còn `railway up` upload thẳng thư mục hiện tại |
| Health check | `healthcheckPath = "/health"`, `healthcheckTimeout = 30` | `healthCheckPath: /health` | Cùng mục đích: chỉ chuyển traffic sang bản mới khi `/health` trả 200 |
| Restart | `restartPolicyType = "ON_FAILURE"`, tối đa 3 lần | Render tự restart, không khai báo | Railway cho cấu hình policy, Render quản lý ngầm |
| Secret | Không ghi trong file, đặt bằng `railway variables set AGENT_API_KEY=...` | `sync: false` (nhập tay trên dashboard) hoặc `generateValue: true` (Render tự sinh) | Cả hai đều không để giá trị secret trong git; Render khai báo *tên* secret ngay trong blueprint |
| Redis / `REDIS_URL` | Tạo Redis plugin, đặt `REDIS_URL` bằng biến tham chiếu trên dashboard | `fromService: {type: keyvalue, property: connectionString}` tự nối | Render nối service bằng khai báo, Railway nối bằng biến tham chiếu |
| PORT | Railway inject `PORT`, CMD dùng `${PORT:-8000}` | Render inject `PORT` (mặc định 10000), cùng CMD | Cả hai đều cấp port động nên app không được cứng port |

### Exercise 3.3: Pipeline CI/CD của Cloud Run (`03-cloud-deployment/production-cloud-run/`)

`cloudbuild.yaml` định nghĩa pipeline Cloud Build gồm 4 bước chạy nối tiếp (`waitFor`), kích hoạt khi push code:

1. **test:** trong container `python:3.11-slim`, cài requirements + pytest, chạy `pytest tests/`. Test fail thì dừng pipeline.
2. **build:** `docker build` image, tag theo `$COMMIT_SHA` và `latest`, dùng `--cache-from` image `latest` để tận dụng layer cache.
3. **push:** đẩy mọi tag lên Container Registry `gcr.io/$PROJECT_ID/ai-agent`.
4. **deploy:** `gcloud run deploy` image theo đúng `$COMMIT_SHA` (truy vết được, rollback được) lên region `asia-southeast1`: min 1 / max 10 instance, 512Mi / 1 CPU, timeout 60 s, `ENVIRONMENT=production`, secret `OPENAI_API_KEY` lấy từ Secret Manager (`--set-secrets`).

`service.yaml` là bản khai báo (Knative) tương đương cho service đó: autoscaling theo `containerConcurrency: 80` (min 1 để tránh cold start, max 10), `livenessProbe` gọi `/health`, `startupProbe` gọi `/ready`, và lấy `OPENAI_API_KEY` / `AGENT_API_KEY` từ Secret Manager qua `secretKeyRef`.

---

## Part 4: API Security

### Exercise 4.1: API Key authentication (`04-api-gateway/develop`)

- **Key được check ở đâu:** hàm `verify_api_key()` (dependency), đọc header `X-API-Key` qua `APIKeyHeader(name="X-API-Key", auto_error=False)`, rồi gắn vào `/ask` bằng `_key: str = Depends(verify_api_key)`. Key đúng lấy từ env `AGENT_API_KEY`.
- **Sai key thì sao:** thiếu header → **401** "Missing API key"; có header nhưng sai → **403** "Invalid API key." (bản mẫu phân biệt 401/403; ở Part 6 tôi trả 401 cho cả hai theo yêu cầu đề).
- **Rotate key:** key đọc từ env lúc khởi động, nên đổi `AGENT_API_KEY` trên platform rồi restart/redeploy là xong, không sửa code. Để rotate không downtime: cho app chấp nhận một danh sách key (cũ + mới) trong thời gian chuyển tiếp, cập nhật client sang key mới, rồi gỡ key cũ.

```text
$ curl -i http://localhost:8000/ask -X POST -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 401 Unauthorized
{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}

$ curl -i http://localhost:8000/ask -X POST -H "X-API-Key: wrong" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 403 Forbidden
{"detail":"Invalid API key."}

$ curl -i http://localhost:8000/ask -X POST -H "X-API-Key: secret-key-123" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 200 OK
{"question":"Hello","answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}
```

### Exercise 4.2: JWT authentication (`04-api-gateway/production`)

**JWT flow:** `POST /auth/token` kiểm tra username/password → `create_token()` ký JWT (HS256, `JWT_SECRET`) chứa `sub`, `role`, `iat`, `exp` (60 phút) → client gửi `Authorization: Bearer <token>` → `verify_token()` xác minh chữ ký và hạn bằng `jwt.decode`, lấy `username`/`role`, không cần tra database mỗi request. Hết hạn → 401, chữ ký sai → 403.

```text
$ curl -i http://localhost:8000/auth/token -X POST -H "Content-Type: application/json" -d '{"username": "student", "password": "demo123"}'
HTTP/1.1 200 OK
{"access_token":"<TOKEN_REDACTED>","token_type":"bearer","expires_in_minutes":60,"hint":"Include in header: Authorization: Bearer <TOKEN_REDACTED>"}

$ curl -i http://localhost:8000/ask -X POST -H "Content-Type: application/json" -d '{"question": "Explain JWT"}'
HTTP/1.1 401 Unauthorized
www-authenticate: Bearer
{"detail":"Authentication required. Include: Authorization: Bearer <token>"}

$ curl -i http://localhost:8000/ask -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question": "Explain JWT"}'
HTTP/1.1 200 OK
{"question":"Explain JWT","answer":"Đây là câu trả lời từ AI agent (mock)...","usage":{"requests_remaining":9,"budget_remaining_usd":2.1e-05}}
```

### Exercise 4.3: Rate limiting

- **Algorithm:** **Sliding window** (log). Mỗi user có một `deque` timestamp; mỗi request xoá các timestamp cũ hơn 60 s, đếm phần còn lại, vượt thì 429.
- **Limit:** user thường **10 request / 60 s** (`rate_limiter_user`), admin 100 request / 60 s (`rate_limiter_admin`).
- **Bypass cho admin:** limiter được chọn theo role trong JWT: `limiter = rate_limiter_admin if role == "admin" else rate_limiter_user`. Tài khoản `teacher` (role admin) được 100 req/phút. Muốn bypass hoàn toàn thì bỏ qua `limiter.check()` khi `role == "admin"`.
- Hạn chế: state nằm trong RAM của process, nên nhiều worker/instance sẽ có bộ đếm riêng và restart là mất. Part 6 chuyển sang Redis.

Vòng lặp 20 request bằng token `student` (token đã dùng 1 request ở 4.2, nên request thứ 10 của vòng lặp là request thứ 11 trong cửa sổ):

```text
req  1 -> 200
req  2 -> 200
...
req  9 -> 200
req 10 -> 429
req 11 -> 429
...
req 20 -> 429

$ curl -i (request 21)
HTTP/1.1 429 Too Many Requests
x-ratelimit-limit: 10
x-ratelimit-remaining: 0
retry-after: 59
{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":59}}

$ curl /me/usage
{"user_id":"student","date":"2026-11-26","requests":10,"input_tokens":40,"output_tokens":304,"cost_usd":0.000188,"budget_usd":1.0,"budget_remaining_usd":0.999812,"budget_used_pct":0.0}
```

### Exercise 4.4: Cost guard

**Bản mẫu (`04-api-gateway/production/cost_guard.py`):** mỗi user có `UsageRecord` theo ngày (token input/output → cost theo giá gpt-4o-mini). `check_budget()` được gọi **trước** khi gọi LLM: vượt budget user ($1/ngày) → **402 Payment Required**; vượt budget toàn hệ thống ($10/ngày) → 503; dùng ≥ 80 % → log cảnh báo. `record_usage()` được gọi **sau** khi gọi LLM để cộng token thực tế. Hạn chế: lưu trong RAM.

**Cách tôi làm ở Part 6 (`06-lab-complete/app/cost_guard.py`), lưu trong Redis:**

- Key theo ngày UTC: `cost:daily:YYYY-MM-DD`. Tự "reset" sang ngày mới vì key mới, và có `EXPIRE` 2 ngày để Redis tự dọn.
- `check_budget()`: `GET` tổng hiện tại; `>= DAILY_BUDGET_USD` → `HTTPException(402)`.
- `record_cost(input_tokens, output_tokens)`: cost = in/1000 × $0.00015 + out/1000 × $0.0006, cộng bằng `INCRBYFLOAT` (atomic, an toàn khi nhiều worker/instance cùng ghi) trong một pipeline cùng `EXPIRE`.
- Vì state nằm trong Redis, mọi worker/instance chia sẻ chung một ngân sách và restart không làm mất số đã tiêu.
- Rate limit bảo vệ **tốc độ** (chống spam/DoS, chia đều tài nguyên); cost guard bảo vệ **tiền** (một user gọi chậm nhưng prompt dài vẫn có thể đốt hết budget). Cần cả hai vì mỗi cái chặn một kiểu lạm dụng mà cái kia không thấy.

---

## Part 5: Scaling & Reliability

### Exercise 5.1: Health checks (`05-scaling-reliability/develop`)

- **`/health` (liveness):** "process còn sống không?". Trả 200 nếu process chạy (kèm uptime, memory). Platform restart container khi endpoint này fail. Không được phụ thuộc DB/Redis, nếu không Redis chết sẽ khiến mọi container bị restart vô ích.
- **`/ready` (readiness):** "đã sẵn sàng nhận traffic chưa?". Trả 503 khi đang khởi động, đang shutdown, hoặc dependency (Redis/DB) không kết nối được. Load balancer tạm ngừng gửi traffic chứ không restart.

```text
$ curl localhost:8000/health
{"status":"ok","uptime_seconds":3.9,"version":"1.0.0","environment":"development","timestamp":"...","checks":{"memory":{"status":"ok","used_percent":79.4}}}
$ curl localhost:8000/ready
{"ready":true,"in_flight_requests":1}
```

### Exercise 5.2: Graceful shutdown

Gửi một request rồi `kill -TERM` process ngay lập tức:

```text
$ curl -X POST "http://localhost:8000/ask?question=Long%20task" &   # rồi kill -TERM $PID
{"answer":"Đây là câu trả lời từ AI agent (mock)..."} [HTTP 200]

--- server log ---
INFO:     Shutting down
INFO:     127.0.0.1:58399 - "POST /ask?question=Long%20task HTTP/1.1" 200 OK
INFO:     Waiting for application shutdown.
... INFO 🔄 Graceful shutdown initiated...
... INFO ✅ Shutdown complete
INFO:     Application shutdown complete.
INFO:     Finished server process [63088]
```

**Request hoàn thành:** log `Shutting down` xuất hiện **trước** dòng `POST /ask ... 200 OK`. Uvicorn nhận SIGTERM thì ngừng nhận kết nối mới nhưng vẫn chờ request đang chạy xong (`timeout_graceful_shutdown=30`), sau đó mới chạy phần shutdown của lifespan và thoát. Lưu ý: handler `signal.signal(SIGTERM, ...)` trong file bị uvicorn ghi đè khi server start (uvicorn cài handler riêng), nên dòng "Received signal 15" chỉ in ra sau cùng. Nếu tự đăng ký handler sau khi uvicorn chạy thì phải gọi lại handler cũ, không thì process không bao giờ tắt.

### Exercise 5.3: Stateless design

State trong RAM (`conversation_history = {}`) hỏng khi scale: mỗi instance có bộ nhớ riêng, load balancer gửi request 2 của cùng user sang instance khác thì instance đó không thấy history; restart/deploy cũng mất sạch. `05-scaling-reliability/production/app.py` lưu session trong Redis (`session:{id}` với `SETEX` TTL 1 h, giữ 20 message gần nhất), nên instance nào cũng đọc/ghi được cùng một state, và agent trở thành stateless, scale ngang thoải mái.

### Exercise 5.4: Load balancing

```text
$ docker compose -p k5-day14-scaling up -d --build --scale agent=3
NAME                       STATUS                    PORTS
k5-day14-scaling-agent-1   Up 10 seconds (healthy)   8000/tcp
k5-day14-scaling-agent-2   Up 10 seconds (healthy)   8000/tcp
k5-day14-scaling-agent-3   Up 10 seconds (healthy)   8000/tcp
k5-day14-scaling-nginx-1   Up 10 seconds             0.0.0.0:8080->80/tcp
k5-day14-scaling-redis-1   Up 20 seconds (healthy)   6379/tcp

# 10 request POST /chat → instance phục vụ (field served_by)
req 1 -> instance-28657b
req 2 -> instance-a078d2
req 3 -> instance-bc58a4
req 4 -> instance-28657b
req 5 -> instance-a078d2
req 6 -> instance-bc58a4
req 7 -> instance-28657b
req 8 -> instance-a078d2
req 9 -> instance-bc58a4
req 10 -> instance-28657b
```

Nginx chia **round-robin** đều cho 3 instance. Thử tắt 1 instance:

```text
$ docker stop k5-day14-scaling-agent-2
req 1 -> HTTP 200
req 2 -> HTTP 200
...
req 6 -> HTTP 200
```

Traffic tự chuyển sang 2 instance còn lại, không có lỗi.

### Exercise 5.5: Test stateless

```text
$ python test_stateless.py
Session ID: 371f96ff-649a-4746-95fc-ff2751d93e16

Request 1: [instance-a078d2]  Q: What is Docker?
Request 2: [instance-bc58a4]  Q: Why do we need containers?
Request 3: [instance-28657b]  Q: What is Kubernetes?
Request 4: [instance-a078d2]  Q: How does load balancing work?
Request 5: [instance-bc58a4]  Q: What is Redis used for?
------------------------------------------------------------
Total requests: 5
Instances used: {'instance-a078d2', 'instance-bc58a4', 'instance-28657b'}
✅ All requests served despite different instances!

--- Conversation History ---
Total messages: 10
✅ Session history preserved across all instances via Redis!
```

**Giải thích:** 5 câu của cùng một session được 3 instance khác nhau phục vụ, nhưng history vẫn đủ 10 message (5 user + 5 assistant). Lý do: không instance nào giữ history trong RAM; mỗi request đọc session từ Redis, append rồi ghi lại. Nếu history nằm trong RAM, mỗi instance chỉ thấy phần của mình (1–2 câu), và request 2 trở đi sẽ mất ngữ cảnh.

---

## Part 6: Final Project — output `check_production_ready.py`

Chạy bản đầy đủ (có Docker) trong `06-lab-complete/`:

```text
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ✅ Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 12/12 tiêu chí đạt · 43/43 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
================================================================
```

Chi tiết Docker: build OK, **image 297 MB**, container chạy được khi không có Redis (`/health` 200), `docker stop` tắt êm với exit code 0 trong 0.4 s.

Tóm tắt thiết kế:

- `config.py`: mọi cấu hình đọc từ env (`PORT`, `ENVIRONMENT`, `LOG_LEVEL`, `AGENT_API_KEY`, `REDIS_URL`, `RATE_LIMIT_PER_MINUTE`, `DAILY_BUDGET_USD`); `AGENT_API_KEY` không có giá trị mặc định.
- `auth.py`: `APIKeyHeader(auto_error=False)` + `secrets.compare_digest` (chống timing attack). Thiếu, sai, hoặc server chưa cấu hình key → 401 (fail closed).
- `redis_client.py`: client lazy (không ping lúc import), timeout 2 s để `/ready` trả 503 nhanh khi Redis chết.
- `rate_limiter.py`: sliding window bằng sorted set (`ZREMRANGEBYSCORE` → `ZCARD` → `ZADD` + `EXPIRE`), key là hash SHA-256 của API key (không lưu key thô), 429 kèm `Retry-After` tính từ request cũ nhất.
- `cost_guard.py`: tổng chi phí theo ngày trong Redis (`INCRBYFLOAT`), vượt → 402.
- `main.py`: log JSON một dòng (`JsonFormatter`), middleware log mỗi request; `/health` không phụ thuộc Redis, `/ready` ping Redis; lỗi Redis → 503, lỗi không lường trước → 500 chung chung (không lộ stack trace); input sai → 422 của Pydantic; lifespan đóng Redis pool khi shutdown (uvicorn đã chờ request đang chạy xong).
- `Dockerfile`: builder tạo venv `/opt/venv`, runtime `python:3.11-slim` chỉ copy venv + code, user `app` non-root, `HEALTHCHECK` bằng Python stdlib, `CMD ["sh","-c","exec uvicorn ... --port ${PORT:-8000} --workers 2"]` để uvicorn là PID 1.
- `docker-compose.yml`: `agent` (build `.`, `.env` optional, `REDIS_URL=redis://redis:6379/0`, `depends_on` redis healthy) + `redis:7-alpine` có healthcheck và volume AOF.

---

## AI log

Tôi dùng **Claude Code (Claude Sonnet 5.5)** trong suốt bài lab. Bảng dưới ghi lại từng lần dùng, AI đưa gì, và tôi tự kiểm tra thế nào.

| # | Tôi dùng AI để | AI đưa ra | Tôi tự sửa / tự kiểm tra thế nào |
|---|---|---|---|
| 1 | Phân tích repo và lập checklist theo RUBRIC / CHECKPOINTS | Checklist CP0–CP8 kèm lưu ý môi trường: Python mặc định trên máy là 3.9 nên tôi tạo venv 3.11; Railway CLI chưa cài | Tôi đối chiếu checklist với `RUBRIC.md` và `SUBMISSION.md` |
| 2 | Viết code các phần TODO của Part 6 (`app/*.py`, `Dockerfile`, `docker-compose.yml`, `.dockerignore`, `.env.example`, `railway.toml`, `render.yaml`) | Code theo bảng tiêu chí trong `06-lab-complete/README.md` | Tôi chạy `check_production_ready.py` bản đầy đủ (có Docker): PASS 12/12, 43/43 checks. Tôi chạy thử bằng `docker compose up`: `/health` 200, `/ready` 200, `/ask` thiếu key 401, body JSON sai 422 và không lộ stack trace. Tôi đọc lại từng file và đối chiếu với bảng tiêu chí |
| 3 | Chạy các bài Part 1, 2, 4, 5 và soạn câu trả lời | Output thật của curl / docker và bản nháp câu trả lời | Mọi output trong bài là output của lệnh tôi đã chạy, không chép từ README. Token JWT được che (`<TOKEN_REDACTED>`). Kích thước image lấy từ `docker image inspect`. Lỗi log JSON bị nuốt ở `01-localhost-vs-production/production` (do `logging.warning()` chạy trước `basicConfig`) tôi đối chiếu lại với log server |
| 4 | Chạy Part 7 (load test, eval, sửa `KNOWLEDGE_BASE`, stack observability, thí nghiệm alert) và soạn `BENCHMARK_REPORT.md` | File JSON / CSV, số đo từ Prometheus / Jaeger và bản nháp báo cáo. Trong quá trình chạy phát hiện cổng 8001 trên máy bị một app khác chiếm, và Dockerfile của stack production thiếu `PYTHONUSERBASE` | Lần eval v1 đầu tiên gọi nhầm vào app ở cổng 8001 nên tôi xoá kết quả đó và chạy lại v1 ở cổng 8011. Mọi số trong báo cáo được lấy từ file JSON / CSV đã nộp; hai nhận xét trong bản nháp chưa có số đo (tỉ lệ lỗi trên panel ở thí nghiệm A, lỗi Locust ở thí nghiệm D) tôi xoá hoặc viết lại cho khớp dữ liệu thật. Trước khi thêm tài liệu vào `KNOWLEDGE_BASE`, tôi dùng `grep` kiểm tra keyword mới chỉ khớp 2 câu đang sai; eval cuối 23/23, 0 regression |
| 5 | Nhận xét ảnh chụp Part 7 | Ảnh Jaeger đầu tiên chỉ là trang Search trống; ảnh trace chậm chưa thấy số ms của span chậm nhất; ảnh trace lỗi mở tab GenAI nên không thấy event `exception` | Tôi chụp lại cho đến khi ảnh thể hiện đủ: span `chat mock-llm-small` 1.7 s trên tổng 1.7 s, trace lỗi có event `exception`, trang Alerts có 2 alert firing. Trace ID trong ảnh khớp với trace ID và dòng log trong `BENCHMARK_REPORT.md` |
| 6 | Deploy agent Part 6 lên Railway (tạo Redis, đặt biến môi trường) | Các lệnh `railway` CLI | Tôi tự đăng nhập Railway. `AGENT_API_KEY` sinh ngẫu nhiên, chỉ đặt trên Railway, không ghi vào repo. Tôi chạy lại 4 lệnh CP6 trên terminal của mình (200 / 200 / 401 / 200) và chụp `screenshots/test.png` |
