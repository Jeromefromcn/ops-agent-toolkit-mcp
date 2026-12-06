import os
import sys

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

# Service health source: "k8s" (in-cluster API) or "compose" (Spring Boot
# Actuator over compose DNS). Read once at import; k3s leaves it unset.
HEALTH_SOURCE = os.environ.get("HEALTH_SOURCE", "k8s")
if HEALTH_SOURCE not in ("k8s", "compose"):
    print(
        f"HEALTH_SOURCE={HEALTH_SOURCE!r} is not 'k8s' or 'compose'; "
        "falling back to the Kubernetes health source.",
        file=sys.stderr,
    )

# Compose service name -> Spring Boot server port (container port, not the
# host-published port). Ports are declared in each service's application.yml
# (most under `on-profile: docker`) in spring-petclinic-microservices.
COMPOSE_SERVICE_PORTS = {
    "api-gateway": 8080,
    "customers-service": 8081,
    "vets-service": 8083,
    "visits-service": 8082,
}

# Health checks are short; don't let an unreachable service stall the tool.
HEALTH_TIMEOUT_SECONDS = 5.0
