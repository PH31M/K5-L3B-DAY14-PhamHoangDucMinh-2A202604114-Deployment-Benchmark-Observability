# Benchmark & Observability Report — Day 14

> Mọi con số lấy từ report JSON trong `reports/`, CSV trong `benchmark-results/`, Prometheus API và Jaeger API khi chạy thật.

**Họ tên:** Pham Hoang Duc Minh — 2A202604114
**Ngày chạy:** 2026-11-26
**Môi trường:** MacBook (Apple M5, 10 CPU, 24 GB RAM), macOS 27.2; Docker Desktop 29.9.2 (10 CPU / 7.7 GB cấp cho VM); Python 3.11.18. Load test và agent chạy cùng máy.

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
|---|---|---|
| p95 latency `/ask` | < 500 ms | Mock LLM mất ~190 ms ở p50. 500 ms để dư cho retrieval + mạng nhưng vẫn bắt được khi tail latency (request chậm ~1.7 s) lọt vào p95. Đây cũng là ngưỡng mặc định của `load_test.py`. Alert production đặt ở 1 s (mức "đang hỏng hẳn") để tránh báo động giả |
| Error rate `/ask` | < 2 % | Upstream LLM mock lỗi 1 % (`MOCK_ERROR_RATE=0.01`) ngay cả khi khoẻ, nên SLO phải cao hơn mức nền này; 2 % cho error budget gấp đôi mức nền. Alert critical đặt ở 5 % |
| Accuracy trên golden dataset | ≥ 85 % | Khớp với ngưỡng job CI quality gate (`.github/workflows/eval.yml`). Không đặt 100 % cho CI vì golden dataset sẽ lớn dần và câu khó mới thêm vào không nên chặn mọi PR; regression (câu từng đúng nay sai) thì luôn bị chặn |

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

### 2.1 Concurrency vs latency (agent v2)

Nguồn: `reports/load_v2_c{1,10,50,100}.json` (300 request mỗi mức, SLO p95 ≤ 500 ms, error ≤ 2 %).

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO |
|---|---|---|---|---|---|---|
| 1 | 4.05 | 193.0 | 223.8 | 1692.3 | 0.33 % | ✅ PASS |
| 10 | 38.85 | 189.9 | 220.5 | 1671.1 | 1.33 % | ✅ PASS |
| 50 | 111.3 | 195.6 | 235.3 | 1681.4 | 1.33 % | ✅ PASS |
| 100 | 65.83 | 382.0 | 3126.4 | 3452.1 | 0.67 % | ❌ FAIL (p95) |

**Nhận xét:** Từ 1 → 10 → 50, RPS tăng gần tuyến tính (4 → 39 → 111) trong khi p50 gần như không đổi (~190 ms). Lý do: mock LLM là I/O-bound (`asyncio.sleep`), một event loop có thể chờ song song nhiều request, nên throughput ≈ concurrency / latency (50 / 0.2 s ≈ 250 theo lý thuyết; đo được 111 vì 300 request chỉ đủ ~6 "đợt", thời gian khởi động và đợt cuối chiếm tỉ lệ lớn).

Ở concurrency 100, hệ thống **bão hoà**: RPS giảm còn 65.8, p50 tăng gấp đôi (382 ms) và p95 vọt lên 3.1 s. Agent develop chỉ chạy **1 process uvicorn**. 100 kết nối mở cùng lúc, cộng với client load test chạy chung máy, làm event loop xếp hàng (CPU-bound phần parse JSON, middleware metrics, log), nên request phải chờ trước khi được xử lý. Muốn đi qua mức này phải scale ngang (nhiều process/instance) chứ không tăng concurrency.

p99 ~1.7 s ở mọi mức thấp vì 3 % request bị làm chậm cố ý (`MOCK_SLOW_RATE=0.03`), xem 2.2.

### 2.2 Tail latency

Nguồn: `reports/load_v2_slow_{0,0.03,0.1}.json` (300 request, concurrency 20, restart agent v2 mỗi lần).

| `MOCK_SLOW_RATE` | avg (ms) | p95 (ms) | p99 (ms) |
|---|---|---|---|
| 0 | 189.5 | 216.6 | 226.5 |
| 0.03 (mặc định) | 264.8 | 442.7 | 1700.7 |
| 0.1 | 396.8 | 1700.0 | 1712.8 |

**Nhận xét:** **p99 nhạy nhất**: chỉ 3 % request chậm đã đẩy p99 từ 227 ms lên 1701 ms (×7.5), trong khi avg chỉ tăng 1.4 lần (190 → 265 ms). Khi tỉ lệ chậm lên 10 % (vượt ngưỡng 5 %) thì cả p95 cũng vọt lên 1700 ms, còn avg vẫn chỉ ~400 ms.

Average che giấu tail: nó trộn 97 % request nhanh với 3 % request rất chậm thành một con số "có vẻ ổn". Nhưng với 1 000 user, 30 người đang chờ gần 2 s, và một trang gọi agent 10 lần sẽ gặp ít nhất một request chậm với xác suất ~26 %. SLO phải đặt theo percentile (p95/p99) để phản ánh trải nghiệm thật của nhóm user tệ nhất.

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`)

Nguồn: `reports/eval_v1.json`, `reports/eval_v2.json`, `reports/eval_v2_fixed.json` (23 câu golden dataset).

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
|---|---|---|---|
| Accuracy | 4.3 % (1/23) | 91.3 % (21/23) | 100 % (23/23) |
| Avg tokens / câu | 56.3 | 109.3 | 115.4 |
| Tổng cost (USD) | 0.000393 | 0.000764 | 0.000806 |
| Cost / câu đúng (USD) | 0.00039315 | 0.00003639 | 0.00003504 |
| Quality gate | FAIL (gate 80 %) | PASS (gate 80 %, 0 regression) | PASS (gate 100 %, 0 regression) |

**Những câu v2 trả lời sai ban đầu và cách tôi sửa:**

| ID | Keyword bị thiếu | Tôi đã sửa gì |
|---|---|---|
| security-02 ("JWT khác gì API key trong xác thực?") | `token`, `hết hạn`, `chữ ký` | Câu hỏi không chứa keyword nào của `KNOWLEDGE_BASE` nên retrieval trả về rỗng và LLM trả lời generic. Thêm tài liệu với keyword `["jwt", "api key", "xác thực"]`, nội dung giải thích JWT là token có chữ ký số, có thời điểm hết hạn |
| scaling-03 ("Kubernetes HPA scale dựa trên những chỉ số nào?") | `cpu`, `memory`, `custom metrics` | Tương tự, thêm tài liệu với keyword `["hpa", "kubernetes", "autoscal"]` nói HPA scale theo CPU, memory hoặc custom metrics |

Trước khi thêm, tôi kiểm tra (`grep` golden dataset) rằng các keyword mới chỉ khớp đúng 2 câu này, nên không cướp retrieval của câu khác. Kết quả: 0 regression. Không sửa `golden_dataset.jsonl`. Cùng nội dung được chép sang `production/utils/mock_llm.py` để stack Docker cũng đạt 100 %.

**Nhận xét về trade-off chất lượng / chi phí / latency giữa v1 và v2:**

v2 thêm bước retrieval (RAG), nên prompt dài gấp ~2 lần (56 → 109 token/câu), tổng cost tăng ~1.9 lần và p95 latency tăng ~35 ms (187 → 223 ms, do thêm ~20 ms retrieval và prompt dài hơn). Đổi lại, accuracy tăng từ 4 % lên 91 %.

Nếu chỉ nhìn "cost / câu", v1 rẻ hơn gần một nửa. Nhưng **cost / câu đúng** của v2 rẻ hơn **~11 lần** ($0.0000364 so với $0.000393), vì v1 tốn tiền cho 22 câu trả lời vô dụng. Sau khi sửa KB, cost / câu đúng còn giảm thêm ($0.0000350) dù tổng cost tăng nhẹ. Đây là lý do so sánh hai phiên bản phải theo cost / câu đúng: một câu sai vẫn tốn tiền mà không tạo ra giá trị.

---

## 4. Observability stack (production)

> **Lỗi trong stack có sẵn:** lần đầu `docker compose up`, container agent crash vòng lặp với `ModuleNotFoundError: No module named 'uvicorn'`. Nguyên nhân: Dockerfile tạo user `agent` với home `/app` nhưng copy package vào `/home/agent/.local`, nên Python tìm sai thư mục user site. Tôi sửa bằng một dòng `ENV PYTHONUSERBASE=/home/agent/.local` trong `production/Dockerfile`.

### 4.1 Screenshot

- [x] Dashboard Grafana khi đang có tải (thấy rõ Golden Signals): [`screenshots/grafana-dashboard.png`](screenshots/grafana-dashboard.png). Ảnh chụp **trong lúc chạy thí nghiệm A + D** (`MOCK_ERROR_RATE=0.2`, 1 trong 2 instance bị `docker pause`), nên Error rate ~18.7 % và Instances up = 1. Số liệu Exercise 7.4 bên dưới đo ở trạng thái bình thường, trước thí nghiệm.
- [x] Một trace chậm trong Jaeger (thấy span nào chiếm thời gian): [`screenshots/jaeger-slow-trace.png`](screenshots/jaeger-slow-trace.png), trace `5e36cee…`: span `chat mock-llm-small` 1.7 s / tổng 1.7 s
- [x] Một trace lỗi trong Jaeger (có event `exception`): [`screenshots/jaeger-error-trace.png`](screenshots/jaeger-error-trace.png), trace `8f9c8d1…`: 503, event `exception` (`LLMError`)
- [x] Trang Alerts của Prometheus với ít nhất 2 alert đang **firing**: [`screenshots/prometheus-alert-firing.png`](screenshots/prometheus-alert-firing.png): `AgentHighErrorRate` + `AgentInstanceDown`

**Exercise 7.4 (30 users Locust, 2 instance, đo bằng Prometheus API):**

1. **p95 = 295 ms, avg = 241 ms.** Khoảng cách nhỏ (~54 ms) cho thấy phân bố latency khá gọn, đa số request ~190–230 ms. Phần chênh là do ~3 % request chậm 1.7 s kéo avg lên, nhưng chưa đủ nhiều để vào p95. Khi khoảng cách giữa p95/p99 và avg lớn dần, đó là dấu hiệu tail latency đang xấu đi (xem thí nghiệm B).
2. **Nginx chia đều:** panel "Requests/s theo instance" cho 10.13 và 10.13 req/s cho 2 instance (round-robin).
3. **Input tokens/s (1431) > output tokens/s (756)** vì v2 nhét tài liệu retrieval vào prompt: input = câu hỏi + context, còn output chỉ là câu trả lời ngắn. Đây là đặc trưng của RAG. Giá output đắt gấp 4 lần input nên vẫn phải theo dõi cả hai.
4. **`curl http://localhost:8080/metrics` trả `404 Not Found` từ Nginx.** `nginx.conf` có `location = /metrics` chặn đường này: metrics chỉ dành cho Prometheus scrape trực tiếp từng agent trong mạng nội bộ Docker. Lộ `/metrics` ra ngoài sẽ làm rò thông tin nội bộ (route, model, chi phí, version) và cho phép người ngoài spam endpoint tốn CPU. Ngoài ra, qua load balancer mỗi lần gọi sẽ trúng một instance khác nhau nên số liệu cũng vô nghĩa.

**Unit test alert rules:** `promtool test rules /p/alert_rules_test.yml` → `SUCCESS`.

### 4.2 Thí nghiệm "phá hệ thống"

Locust chạy nền 30 users suốt thí nghiệm, 2 instance agent. Thời gian được đo bằng cách poll `GET /api/v1/alerts` mỗi 3 giây từ lúc lệnh `docker compose up -d` (hoặc `docker pause`) trả về.

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | `AgentHighErrorRate` | **85 s** (pending sau 25 s). Lần chạy lại: 79 s | Error rate `/ask` (5xx) |
| B | `MOCK_SLOW_RATE=0.3` | `AgentHighLatencyP95` | **136 s** (pending sau 16 s; `for: 2m`) | Latency p50/p95/p99: p95 = 1.91 s, p99 = 1.98 s nhưng avg chỉ 0.60 s |
| C | `LLM_MODEL=mock-llm-large` | `LLMCostBurnRateHigh` | Pending sau ~90 s; quan sát thấy firing ở lần đo kế tiếp (~3 phút sau khi đổi), không bấm giờ chính xác | Cost USD/giờ: $2.39 → $35.25 (×14.8); p95 0.29 → 0.69 s |
| D | `docker pause k5-day14-observability-agent-2` | `AgentInstanceDown` | **40 s** (pending sau 10 s; `for: 30s`). Lần chạy lại: 40 s | Instances up: 2 → 1 |
| E | `AGENT_VERSION=v1` | Không có alert mới | n/a | Tokens/s giảm một nửa (input 1418 → 685), p95 giảm (0.29 → 0.20 s), cost/giờ giảm ($2.39 → $1.18). Mọi thứ trông "tốt hơn" |

Ghi chú:
- Thời gian tới firing ≈ thời gian để rate cửa sổ `[1m]` vượt ngưỡng (~15–40 s, cộng chu kỳ scrape và evaluation 15 s) + thời gian `for:` của rule. Vì vậy D nhanh nhất (`up` đổi ngay, `for: 30s`) và B chậm nhất (`for: 2m`).
- `LLMCostBurnRateHigh` **đã firing sẵn** trước thí nghiệm, trong lúc chạy Locust 100 users ở mục 5 ($4.56/giờ). Ở tải nền 30 users, chi phí đo được ~$2.4/giờ, sát ngưỡng $2/giờ, nên alert này dễ bật/tắt liên tục (flapping). Ngưỡng nên tính theo budget thật và lưu lượng kỳ vọng, hoặc dùng cửa sổ dài hơn.
- Ở D, request nào Nginx gửi vào instance đang bị pause sẽ kẹt ở Nginx tới timeout, chưa bao giờ được agent xử lý xong, nên metric Error rate của agent không đếm chúng (README mục 2.6). Đây là lý do cần giám sát thêm ở tầng load balancer.

**Thí nghiệm E không làm alert nào firing. Tôi sẽ phát hiện loại sự cố này trong production bằng cách nào?**

Đây là **lỗi chất lượng**, không phải lỗi hạ tầng: agent vẫn trả 200 nhanh, thậm chí rẻ hơn, nhưng trả lời sai. Metric hạ tầng (latency, error, up) không thể thấy. Cách phát hiện:

1. **Chặn trước khi deploy:** quality gate trong CI (`run_eval.py --min-accuracy 0.85` + so baseline). Bản v1 chỉ đạt 4.3 %, nên sẽ bị chặn ngay ở PR.
2. **Giám sát online:** chạy eval golden dataset định kỳ (vd mỗi 15 phút) với production và đẩy `eval_accuracy` thành metric Prometheus có alert. Thêm canary/shadow deploy để so sánh chất lượng bản mới với bản cũ trên traffic thật.
3. **Proxy metric:** retrieval hit ratio, tỉ lệ câu trả lời generic/fallback, độ dài câu trả lời, phản hồi 👍/👎 của user, rồi alert khi các chỉ số này lệch đột ngột. Panel "bảng version" cũng giúp đối chiếu thời điểm đổi version với thời điểm chất lượng giảm.

### 4.3 Debug bằng trace

Chọn 1 trace chậm nhất trong 5 phút gần nhất (Jaeger API v3, 1 000 trace):

- `trace_id`: `5e36cee76bb7d2732accdd2be2b9beda`
- Tổng thời gian: 1726.8 ms
- Span chiếm nhiều thời gian nhất: `chat mock-llm-small` (1698.5 ms, 98.4 %). `agent.retrieve_context` chỉ 25.1 ms (1.5 %). Nút thắt nằm hoàn toàn ở upstream LLM (request bị `MOCK_SLOW_RATE` làm chậm), không phải ở code agent hay retrieval.
- Dòng log tương ứng (grep theo `trace_id` trong `docker compose logs agent`):

```json
{"ts": "2026-11-26T15:42:46.294194+00:00", "level": "INFO", "service": "observable-agent", "instance": "2698d95af130", "event": "llm_call", "trace_id": "5e36cee76bb7d2732accdd2be2b9beda", "span_id": "e6e2bbc95dff6f31", "request_id": "08e63f929512", "model": "mock-llm-small", "agent_version": "v2", "input_tokens": 74, "output_tokens": 37, "cost_usd": 3.3e-05, "llm_ms": 1694.5}
{"ts": "2026-11-26T15:42:46.295029+00:00", "level": "INFO", "service": "observable-agent", "instance": "2698d95af130", "event": "http_request", "trace_id": "5e36cee76bb7d2732accdd2be2b9beda", "span_id": "e6e2bbc95dff6f31", "request_id": "08e63f929512", "method": "POST", "route": "/ask", "status": 200, "ms": 1726.0}
```

Trace lỗi: `8f9c8d16c1977625c9ba5647ebbe5643` (115.4 ms). Span `chat mock-llm-small` có status ERROR và event `exception` (`utils.mock_llm.LLMError: Upstream LLM error: 503 Service Unavailable (mock)`), lan lên `agent.run` và `POST /ask`. Log tương ứng:

```json
{"ts": "2026-11-26T15:42:43.143578+00:00", "level": "INFO", "service": "observable-agent", "instance": "cae45b19605b", "event": "llm_error", "trace_id": "8f9c8d16c1977625c9ba5647ebbe5643", "span_id": "fd0e7200899868c8", "request_id": "7545a2ca04b4", "error": "Upstream LLM error: 503 Service Unavailable (mock)"}
```

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

Nguồn: `benchmark-results/scale_1_stats.csv`, `benchmark-results/scale_3_stats.csv` (dòng `POST /ask`).

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | 60.21 | 190 | 230 | 1700 | 66 / 7181 (0.92 %) |
| 3 | 59.65 | 200 | 230 | 1700 | 57 / 7113 (0.80 %) |

(Aggregated, gồm cả `GET /health`: 66.33 so với 65.76 RPS.)

**Giải thích kết quả:** Scale từ 1 lên 3 instance **không cải thiện** RPS hay p95. Lý do: hệ thống chưa bao giờ bão hoà ở 1 instance.

- **Throughput bị giới hạn bởi tải sinh ra, không phải bởi agent.** Mỗi user Locust chờ `between(0.5, 2)` s giữa các request, trung bình ~1.25 s, cộng ~0.23 s response, tức ~0.68 req/s/user × 100 users ≈ 67 req/s, đúng bằng số đo được. Thêm instance không làm user gửi nhanh hơn.
- **Latency bị chặn dưới bởi LLM upstream.** Trace cho thấy span LLM chiếm ~98 % thời gian request. Agent là async I/O-bound nên 1 instance (giới hạn 0.5 CPU) đủ giữ ~60 request chờ LLM song song. p50 190 ms và p99 1700 ms là latency của chính mock LLM (bình thường và chậm), scale ngang không rút ngắn được.
- Failures (~0.8–0.9 %) là lỗi 503 có chủ đích của `MOCK_ERROR_RATE=0.01`, không do quá tải.

Nút thắt thật nằm ở **LLM provider**: muốn giảm p95/p99 phải xử lý ở đó (timeout + retry/hedging cho request chậm, cache câu trả lời, model nhanh hơn, streaming), chứ không phải thêm instance agent. Scale ngang chỉ có ích khi CPU/event loop của agent bão hoà, như ở concurrency 100 của mục 2.1 với một process duy nhất.

---

## 6. Kết luận

- 3 điều tôi học được về benchmark & observability:
  1. **Average nói dối, percentile nói thật.** 3 % request chậm làm p99 tăng 7.5 lần trong khi avg gần như không đổi. SLO và alert phải theo p95/p99.
  2. **Metric hạ tầng không thấy lỗi chất lượng.** Đổi sang v1 làm accuracy rơi từ 91 % xuống 4 % mà mọi dashboard đều xanh, thậm chí "đẹp" hơn (rẻ hơn, nhanh hơn). Cần eval/quality gate như một tín hiệu giám sát riêng. Và so sánh phiên bản phải theo cost / câu đúng, không theo cost / câu.
  3. **Trace + log có chung `trace_id` rút ngắn debug từ đoán sang chỉ đúng chỗ.** Từ một con số p99 cao, trace chỉ ra ngay 98 % thời gian nằm ở span LLM, và log cho biết model, token, instance. Scale ngang cũng không giúp gì khi nút thắt là upstream, điều mà benchmark scaling chứng minh bằng số.
- Nếu đưa agent này lên production thật, tôi sẽ thêm metric / alert nào nữa?
  - **Eval accuracy định kỳ** (`agent_eval_accuracy`) + alert khi giảm dưới 85 %; retrieval hit ratio + alert khi giảm đột ngột.
  - **Error-budget burn-rate alert** nhiều cửa sổ (1h/6h) thay vì ngưỡng tĩnh, để giảm flapping như `LLMCostBurnRateHigh` ở trên.
  - **Metric ở tầng Nginx/load balancer** (5xx/504, upstream response time) và **synthetic check từ bên ngoài**, vì lỗi ở thí nghiệm D không hiện trên metric của agent.
  - **Chi phí theo user/API key** và % daily budget đã dùng (cảnh báo ở 80 %), cùng p95 latency riêng của LLM call (`llm_request_duration_seconds`) để tách lỗi do provider với lỗi do agent.
