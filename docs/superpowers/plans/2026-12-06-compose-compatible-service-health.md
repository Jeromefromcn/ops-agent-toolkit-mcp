# Compose-Compatible Service Health Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make `get_service_health` work against the compose dev/eval sandbox via a `HEALTH_SOURCE` switch, leaving the Kubernetes path unchanged.

**Architecture:** `settings.py` gains `HEALTH_SOURCE` plus a compose service-to-port map. `tools/discovery.py` keeps the existing Kubernetes `service_health(...)` and gains `service_health_compose(...)`, which calls each service's Spring Boot Actuator `/actuator/health` over compose DNS and returns the same top-level and per-instance schema. `get_service_health` reads `settings.HEALTH_SOURCE` and dispatches; only `"compose"` selects the new path.

**Tech Stack:** Python, `httpx` (async), `pytest`, MCP `FastMCP`.

**Spec:** `docs/specs/2026-12-06-compose-compatible-tools-design.md`

## Global Constraints

- Read-only: do not add write-capable tools, and do not change `@audited` or drop it from `get_service_health`.
- `HEALTH_SOURCE` defaults to `k8s`; recognized values are exactly `k8s` and `compose`.
- Compose port map (container ports, not host-published): `api-gateway: 8080`, `customers-service: 8081`, `visits-service: 8082`, `vets-service: 8083`.
- `HEALTH_TIMEOUT_SECONDS = 5.0`.
- Kubernetes output fields and values must not change; do not rename existing fields. Compose returns `"source": "compose"`.
- Use only the existing dependencies (`httpx`); do not add a new test/mocking library.
- Test commands run with the repo virtualenv: `.venv/bin/python -m pytest`.

## File Structure

- `settings.py` — module-level configuration constants (modified).
- `tools/discovery.py` — both health sources and the dispatch (modified).
- `tests/test_discovery_compose.py` — compose path and dispatch tests (created; existing k8s tests stay untouched in `tests/test_discovery.py`).
- `README.md`, `CLAUDE.md` — operator documentation (modified).

## Review Focus

- An unrecognized `HEALTH_SOURCE` value (e.g. a typo `composee`) must not crash the tool; it falls back to the Kubernetes path so the default/k3s behaviour is preserved (test: `test_unrecognized_source_falls_back_to_kubernetes`, Task 2).
- A `200` response whose body is not JSON, or is JSON without `status`, must be reported as `critical`, not raise (tests: `test_malformed_200_body_is_critical`, `test_200_without_status_is_critical`, Task 1).
- A timeout must behave like a connection error: one `critical` instance with an `error` string (test: `test_timeout_is_critical_with_error`, Task 1).
- A `200` with a status other than `UP` (e.g. `OUT_OF_SERVICE`) must be `critical` (test: parametrized `test_non_up_status_is_critical`, Task 1).
- A mistyped or unknown service name must return `registered: false` with a `note` and make no outbound HTTP request (test: `test_unknown_service_is_not_registered_without_http_call`, Task 1).

---

### Task 1: Compose health check

**Files:**
- Modify: `settings.py` (append after the `K8S_*` constants)
- Modify: `tools/discovery.py` (imports and two new functions)
- Create: `tests/test_discovery_compose.py`

**Interfaces:**
- Consumes: `audit.audited`, the existing `httpx` import in `tools/discovery.py`.
- Produces:
  - `settings.HEALTH_SOURCE: str` (default `"k8s"`)
  - `settings.COMPOSE_SERVICE_PORTS: dict[str, int]`
  - `settings.HEALTH_TIMEOUT_SECONDS: float`
  - `tools.discovery.compose_client() -> httpx.AsyncClient`
  - `tools.discovery.service_health_compose(client: httpx.AsyncClient, service: str) -> dict`

- [ ] **Step 1: Write the failing tests**

Create `tests/test_discovery_compose.py` with these tests. (Dispatch tests are added in Task 2.)

```python
import asyncio

import httpx
import pytest

from tools.discovery import service_health_compose


def run(coro):
    return asyncio.run(coro)


def _client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _respond(status_code=200, json_body=None, content=None):
    def handler(request):
        assert str(request.url) == "http://customers-service:8081/actuator/health"
        if content is not None:
            return httpx.Response(status_code, content=content)
        return httpx.Response(status_code, json=json_body)

    return _client(handler)


def test_up_is_passing():
    async def go():
        async with _respond(json_body={"status": "UP"}) as client:
            return await service_health_compose(client, "customers-service")

    assert run(go()) == {
        "service": "customers-service",
        "registered": True,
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
                "restart_count": None,
            }
        ],
    }


@pytest.mark.parametrize("status", ["DOWN", "OUT_OF_SERVICE"])
def test_non_up_status_is_critical(status):
    async def go():
        async with _respond(json_body={"status": status}) as client:
            return await service_health_compose(client, "customers-service")

    result = run(go())

    assert result["instances"][0]["status"] == "critical"
    assert result["healthy_instance_count"] == 0


def test_non_200_is_critical():
    async def go():
        async with _respond(status_code=503, json_body={"status": "DOWN"}) as client:
            return await service_health_compose(client, "customers-service")

    assert run(go())["instances"][0]["status"] == "critical"


def test_connection_error_is_critical_with_error():
    def handler(request):
        raise httpx.ConnectError("connection refused")

    async def go():
        async with _client(handler) as client:
            return await service_health_compose(client, "customers-service")

    instance = run(go())["instances"][0]

    assert instance["status"] == "critical"
    assert instance["error"] == "connection refused"


def test_timeout_is_critical_with_error():
    def handler(request):
        raise httpx.ReadTimeout("timed out")

    async def go():
        async with _client(handler) as client:
            return await service_health_compose(client, "customers-service")

    instance = run(go())["instances"][0]

    assert instance["status"] == "critical"
    assert instance["error"] == "timed out"


def test_malformed_200_body_is_critical():
    async def go():
        async with _respond(content=b"not json") as client:
            return await service_health_compose(client, "customers-service")

    instance = run(go())["instances"][0]

    assert instance["status"] == "critical"
    assert "error" not in instance


def test_200_without_status_is_critical():
    async def go():
        async with _respond(json_body={"other": "value"}) as client:
            return await service_health_compose(client, "customers-service")

    assert run(go())["instances"][0]["status"] == "critical"


def test_unknown_service_is_not_registered_without_http_call():
    def handler(request):
        raise AssertionError("no HTTP request should be made for an unknown service")

    async def go():
        async with _client(handler) as client:
            return await service_health_compose(client, "not-a-service")

    assert run(go()) == {
        "service": "not-a-service",
        "registered": False,
        "source": "compose",
        "instance_count": 0,
        "note": "not a known compose service",
    }
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_discovery_compose.py -v`
Expected: FAIL with `ImportError: cannot import name 'service_health_compose'`.

- [ ] **Step 3: Add the settings constants**

Append to `settings.py`:

```python
# Service health source: "k8s" (in-cluster API) or "compose" (Spring Boot
# Actuator over compose DNS). Read once at import; k3s leaves it unset.
HEALTH_SOURCE = os.environ.get("HEALTH_SOURCE", "k8s")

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
```

- [ ] **Step 4: Implement `compose_client` and `service_health_compose`**

In `tools/discovery.py`, import `settings` itself (so the dispatch in Task 2 reads a patchable module attribute) and the three constants:

```python
import settings
from settings import COMPOSE_SERVICE_PORTS, HEALTH_TIMEOUT_SECONDS, K8S_NAMESPACE
```

Add `compose_client() -> httpx.AsyncClient` returning `httpx.AsyncClient(timeout=HEALTH_TIMEOUT_SECONDS)`.

Add `async def service_health_compose(client: httpx.AsyncClient, service: str) -> dict` with this behaviour:

1. `port = COMPOSE_SERVICE_PORTS.get(service)`. If `None`, return exactly:
   `{"service": service, "registered": False, "source": "compose", "instance_count": 0, "note": "not a known compose service"}`.
2. `GET http://{service}:{port}/actuator/health` inside `try` / `except httpx.HTTPError as exc`; on exception keep `error = str(exc)` (this covers connection errors and timeouts).
3. On success, only a `200` is considered; parse `resp.json()` inside a nested `try` / `except ValueError` (treat a parse failure as no status). `status = "passing"` only when the parsed body is a `dict` and `body.get("status") == "UP"`; otherwise `"critical"`.
4. Build the instance as `{"pod": service, "node": "local", "address": service, "port": port, "status": status, "restart_count": None}` and add `"error": error` only when an `httpx.HTTPError` occurred (not for malformed bodies or non-200s).
5. Return `{"service": service, "registered": True, "source": "compose", "instance_count": 1, "healthy_instance_count": 1 if status == "passing" else 0, "instances": [instance]}`.

Do not modify `service_health(...)` or `get_service_health(...)` in this task.

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_discovery_compose.py -v`
Expected: PASS (9 tests).

- [ ] **Step 6: Run the whole suite**

Run: `.venv/bin/python -m pytest -q`
Expected: PASS, existing 5 tests plus the 9 new ones.

- [ ] **Step 7: Commit**

```bash
git add settings.py tools/discovery.py tests/test_discovery_compose.py
git commit -m "Add compose Actuator health check for get_service_health"
```

---

### Task 2: Dispatch on `HEALTH_SOURCE`

**Files:**
- Modify: `tools/discovery.py` (`get_service_health`)
- Modify: `tests/test_discovery_compose.py` (append dispatch tests)

**Interfaces:**
- Consumes: `settings.HEALTH_SOURCE`, `compose_client()`, `service_health_compose(client, service)` (Task 1); existing `k8s_client()`, `service_health(client, namespace, service)`, `K8S_NAMESPACE`.
- Produces: `get_service_health(service: str) -> dict` — `"compose"` selects the Actuator path; every other value selects Kubernetes.

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_discovery_compose.py`:

```python
from tools import discovery


def _k8s_empty_client():
    def handler(request):
        assert request.url.path.endswith("/endpointslices")
        return httpx.Response(200, json={"items": []})

    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="https://k8s.test"
    )


def test_compose_source_dispatches_to_actuator(monkeypatch):
    monkeypatch.setattr(discovery.settings, "HEALTH_SOURCE", "compose")
    monkeypatch.setattr(
        discovery, "compose_client", lambda: _respond(json_body={"status": "UP"})
    )

    result = run(discovery.get_service_health("customers-service"))

    assert result["source"] == "compose"
    assert result["instances"][0]["status"] == "passing"


def test_k8s_source_dispatches_to_kubernetes(monkeypatch):
    monkeypatch.setattr(discovery.settings, "HEALTH_SOURCE", "k8s")
    monkeypatch.setattr(discovery, "k8s_client", _k8s_empty_client)

    result = run(discovery.get_service_health("customers-service"))

    assert result == {
        "service": "customers-service",
        "registered": False,
        "source": "kubernetes",
        "instance_count": 0,
    }


def test_unrecognized_source_falls_back_to_kubernetes(monkeypatch):
    monkeypatch.setattr(discovery.settings, "HEALTH_SOURCE", "composee")
    monkeypatch.setattr(discovery, "k8s_client", _k8s_empty_client)

    result = run(discovery.get_service_health("customers-service"))

    assert result["source"] == "kubernetes"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_discovery_compose.py -v -k "dispatch or source"`
Expected: FAIL — `test_compose_source_dispatches_to_actuator` returns the Kubernetes path (no `compose_client` call), so `source` is `"kubernetes"`.

- [ ] **Step 3: Implement the dispatch**

Replace the body of `get_service_health` in `tools/discovery.py` with:

```python
@audited
async def get_service_health(service: str) -> dict:
    """Check a service's instances and readiness.

    Kubernetes source: one entry per pod with ready status and restart count
    (EndpointSlices + pods). Compose source: one entry from the service's Spring
    Boot Actuator health endpoint. In compose, DOWN can mean an unhealthy
    dependency rather than this service, and api-gateway's health may aggregate
    downstream checks."""
    if settings.HEALTH_SOURCE == "compose":
        async with compose_client() as client:
            return await service_health_compose(client, service)
    async with k8s_client() as client:
        return await service_health(client, K8S_NAMESPACE, service)
```

The `else` is intentionally every value other than `"compose"` (including unset/`k8s`/typos), which preserves the existing default and k3s behaviour.

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_discovery_compose.py -v`
Expected: PASS (12 tests).

- [ ] **Step 5: Run the whole suite**

Run: `.venv/bin/python -m pytest -q`
Expected: PASS (17 tests).

- [ ] **Step 6: Commit**

```bash
git add tools/discovery.py tests/test_discovery_compose.py
git commit -m "Dispatch get_service_health on HEALTH_SOURCE"
```

---

### Task 3: Document the switch

**Files:**
- Modify: `README.md`
- Modify: `CLAUDE.md`

**Interfaces:**
- Consumes: the values and behaviour implemented in Tasks 1–2.
- Produces: operator-facing documentation only; no code.

- [ ] **Step 1: Update the README tool table and add a health-source section**

Change the `get_service_health` table row's Backend cell to `Kubernetes API or Spring Boot Actuator (HEALTH_SOURCE)` and its Purpose cell to `Per-instance readiness and restart counts`.

Add a `## Health source` section before `## Design principles`:

```markdown
## Health source

`get_service_health` reads `HEALTH_SOURCE` at startup:

| Value | Behaviour |
|---|---|
| `k8s` (default) | In-cluster Kubernetes API: EndpointSlices + pods, per-pod readiness and restart counts. |
| `compose` | HTTP `GET http://<service>:<port>/actuator/health`; `200` with `status: "UP"` is `passing`, anything else is `critical`. |

Compose mode uses this container-port map, kept in `settings.py`:

| Service | Port |
|---|---|
| `api-gateway` | 8080 |
| `customers-service` | 8081 |
| `visits-service` | 8082 |
| `vets-service` | 8083 |

The `lab-environment` compose file sets `HEALTH_SOURCE=compose`; the k3s deployment leaves it unset (defaults to `k8s`). In compose mode, `DOWN` can mean an unhealthy dependency rather than the service itself, and `api-gateway`'s health may aggregate downstream checks.
```

- [ ] **Step 2: Add a short section to `CLAUDE.md`**

After `## Project`, add:

```markdown
## Health source

`get_service_health` dispatches on `HEALTH_SOURCE` (`k8s` default, `compose` for the compose sandbox). Compose mode uses the `COMPOSE_SERVICE_PORTS` map in `settings.py`; the ports come from each service's `application.yml` in `spring-petclinic-microservices` (most under `on-profile: docker`), not the compose file's host mappings.
```

- [ ] **Step 3: Verify the docs and the suite**

Run:

```bash
.venv/bin/python -m pytest -q
grep -n "HEALTH_SOURCE" README.md CLAUDE.md
grep -n "8080\|8081\|8082\|8083" README.md
```

Expected: 17 tests pass; each grep prints the documented lines; the README ports match `settings.COMPOSE_SERVICE_PORTS` and the compose file.

- [ ] **Step 4: Commit**

```bash
git add README.md CLAUDE.md
git commit -m "Document HEALTH_SOURCE and the compose port map"
```

---

## Acceptance Check

After all tasks:

1. `.venv/bin/python -m pytest -q` passes.
2. With `HEALTH_SOURCE=k8s` (or unset), `get_service_health` returns the unchanged Kubernetes schema (`source: "kubernetes"`, EndpointSlice/pod fields).
3. With `HEALTH_SOURCE=compose` and the compose stack up, each of the four services returns one instance with `source: "compose"` and a `passing`/`critical` status from `/actuator/health`.
4. `run-eval.sh` in `lab-environment` completes a scenario with `get_service_health` in the tool list.
