import os

# Defaults assume this server runs inside the lab-environment docker-compose
# network, reaching each backend by service name (see that repo's
# docker-compose.yml). Override via env vars when running standalone.
LOKI_URL = os.environ.get("LOKI_URL", "http://loki:3100")
PROMETHEUS_URL = os.environ.get("PROMETHEUS_URL", "http://prometheus:9090")
JAEGER_URL = os.environ.get("JAEGER_URL", "http://jaeger:16686")
CONSUL_URL = os.environ.get("CONSUL_URL", "http://consul:8500")

HTTP_TIMEOUT_SECONDS = float(os.environ.get("HTTP_TIMEOUT_SECONDS", "10"))

# In-cluster Kubernetes API access for get_service_health (service account
# token + CA mounted by the kubelet).
K8S_API_URL = os.environ.get("K8S_API_URL", "https://kubernetes.default.svc")
K8S_NAMESPACE = os.environ.get("K8S_NAMESPACE", "lab-environment")
K8S_SA_DIR = os.environ.get("K8S_SA_DIR", "/var/run/secrets/kubernetes.io/serviceaccount")
