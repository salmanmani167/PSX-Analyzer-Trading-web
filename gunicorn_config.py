"""
Gunicorn Configuration for PSX Analyzer
"""
import multiprocessing

# Server socket
bind = "127.0.0.1:5000"
backlog = 2048

# Worker processes
workers = multiprocessing.cpu_count() * 2 + 1
worker_class = "sync"
worker_connections = 1000
timeout = 300
keepalive = 2

# Logging
accesslog = "/var/log/gunicorn/psx-access.log"
errorlog = "/var/log/gunicorn/psx-error.log"
loglevel = "info"

# Process naming
proc_name = "psx-analyzer"

# Server mechanics
daemon = False
pidfile = "/var/run/gunicorn/psx-analyzer.pid"
