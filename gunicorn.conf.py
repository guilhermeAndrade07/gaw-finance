import os

bind = '0.0.0.0:8000'
# Fixo e ajustável por GUNICORN_WORKERS. Não usar cpu_count(): dentro do container ele
# conta os núcleos da máquina inteira, não o limite do container. Cada processo usa
# ~70 MB; 3 cabem com folga nos 512 MB de cada réplica do app (stack.yml).
workers = int(os.environ.get('GUNICORN_WORKERS', '3'))
timeout = 120
graceful_timeout = 30
keepalive = 5
max_requests = 1000
max_requests_jitter = 50
loglevel = os.environ.get('GUNICORN_LOG_LEVEL', 'info')
accesslog = '-'
errorlog = '-'
