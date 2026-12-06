# Compose-Compatible Service Health

Date: 2026-12-06

## Context

- The primary dev/eval environment is compose; see
  `lab-environment: docs/superpowers/specs/2026-12-06-compose-primary-dev-environment-design.md`.
- `get_service_health` currently builds a Kubernetes API client from
  `/var/run/secrets/kubernetes.io/serviceaccount/{token,ca.crt}` and reads
  EndpointSlices plus pods. On compose there is no Kubernetes API and no
  service account, so the tool raises.
- `query_metric` builds `metric{service="<name>"}`. The lab-environment compose
  change adds that label to Prometheus, so no metrics change is required here.
- The eval harness calls `get_service_health` from the tool list. A broken tool
  changes the agent's evidence and therefore the benchmark.

## Decision

Add an environment switch, `HEALTH_SOURCE`:

- `k8s` (default): the existing behaviour, unchanged.
- `compose`: HTTP health checks against each service's Spring Boot Actuator
  endpoint.

The switch is read once at process start. No other tool changes.

## Design

### `settings.py`

```python
HEALTH_SOURCE = os.environ.get("HEALTH_SOURCE", "k8s")

COMPOSE_SERVICE_PORTS = {
    "api-gateway": 8080,
    "customers-service": 8081,
    "vets-service": 8083,
    "visits-service": 8082,
}

HEALTH_TIMEOUT_SECONDS = 5.0
```

The port map lives in one place. If a compose port changes, update this map
together with that service's `application.yml` (`on-profile: docker`) in
`spring-petclinic-microservices`.

### `tools/discovery.py`

`get_service_health(service)` dispatches on `HEALTH_SOURCE`:

- `k8s` -> the current `service_health()` implementation.
- `compose` -> `service_health_compose(service)`.

Compose behaviour:

1. Resolve `<service>:<port>` from `COMPOSE_SERVICE_PORTS`.
2. Unknown service -> `registered: false`, `instance_count: 0`, with a `note`.
3. `GET http://<service>:<port>/actuator/health`.
4. `200` and `status == "UP"` -> `passing`; anything else -> `critical`.
5. Connection error or timeout -> one instance with `status: "critical"` and an
   `error` string. The service exists in the compose file; unreachable is a
   health finding, not an unknown service.

The output keeps the existing top-level and per-instance keys, so the agent sees
one stable schema:

```json
{
  "service": "customers-service",
  "registered": true,
  "source": "compose",
  "instance_count": 1,
  "healthy_instance_count": 1,
  "instances": [
    {
      "pod": "customers-service",
      "node": "local",
      "address": "customers-service",
      "port": 8081,
      "status": "passing",
      "restart_count": null
    }
  ]
}
```

For k8s, keep the existing fields and values. Only add `source: "compose"` on the
new path; do not rename existing fields.

### Tests

Unit tests with a mocked HTTP client; no live compose required:

- `UP` -> passing.
- `DOWN` -> critical.
- non-200 -> critical.
- connection error -> critical with an `error` string.
- unknown service -> `registered: false`.
- `HEALTH_SOURCE=k8s` still calls the Kubernetes path (mock the client).

Use the existing `pytest` layout in `tests/`.

### README and `CLAUDE.md`

Document:

- `HEALTH_SOURCE=compose|k8s`, default `k8s`.
- The compose service-to-port map.
- That the lab-environment compose file sets `HEALTH_SOURCE=compose`, while the
  k3s deployment leaves it unset.

## Acceptance

1. With compose up and `HEALTH_SOURCE=compose`, all four services return
   `passing`.
2. With `HEALTH_SOURCE=k8s`, the existing behaviour is unchanged.
3. Unit tests cover both paths.
4. `run-eval.sh` completes a scenario with `get_service_health` in the tool
   list.

## Risks

- Actuator health can be `DOWN` when a dependency is down. That is a useful
  signal, not a bug; document it in the tool description.
- Port-map drift: keep it in `settings.py` and update it with the compose file.
- The gateway's health may aggregate downstream checks. This is acceptable and
  should be noted in the tool description.
- Do not add write-capable tools or change the audit decorator.

## Rollout

After the lab-environment compose changes and before the docker-gitops
demotion. The k8s path is untouched, so the k3s demo keeps working with the
default.
