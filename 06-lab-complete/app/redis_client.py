"""
Kết nối Redis dùng chung cho rate limiter và cost guard.

  • Đọc REDIS_URL từ config
  • Client được tạo "lazy": redis-py chỉ mở kết nối ở lệnh đầu tiên, nên app vẫn
    khởi động được khi Redis chưa sẵn sàng (không ping lúc import)
  • redis_healthy() dùng cho GET /ready: Redis không kết nối được → False
"""
import redis

from app.config import settings

r = redis.from_url(
    settings.redis_url,
    decode_responses=True,
    socket_connect_timeout=2,   # /ready trả 503 nhanh thay vì treo khi Redis chết
    socket_timeout=2,
    health_check_interval=30,
)


def redis_healthy() -> bool:
    try:
        return bool(r.ping())
    except redis.RedisError:
        return False
