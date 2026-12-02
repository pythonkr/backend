import os

from core.observability import configure_opentelemetry

bind = os.environ.get("GUNICORN_BIND", "0.0.0.0:8000")
workers = int(os.environ.get("GUNICORN_WORKERS", "4"))
timeout = int(os.environ.get("GUNICORN_TIMEOUT", "30"))
max_requests = int(os.environ.get("GUNICORN_MAX_REQUESTS", "1000"))
max_requests_jitter = int(os.environ.get("GUNICORN_MAX_REQUESTS_JITTER", "100"))
# gunicorn 27 부터 기본으로 $HOME 에 control 소켓을 만드는데, nobody 는 홈이 없어 에러 로그만 남는다.
control_socket_disable = True


def post_fork(server, worker):
    configure_opentelemetry(role="api")
