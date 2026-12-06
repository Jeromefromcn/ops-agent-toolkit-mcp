import asyncio

import httpx
import pytest

from tools import discovery
from tools.discovery import compose_client, service_health_compose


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


def test_compose_client_uses_the_health_timeout():
    async def go():
        async with compose_client() as client:
            return client.timeout

    assert run(go()) == httpx.Timeout(5.0)


@pytest.mark.parametrize(
    "service,port",
    [
        ("api-gateway", 8080),
        ("customers-service", 8081),
        ("visits-service", 8082),
        ("vets-service", 8083),
    ],
)
def test_port_map_entry(service, port):
    def handler(request):
        assert str(request.url) == f"http://{service}:{port}/actuator/health"
        return httpx.Response(200, json={"status": "UP"})

    async def go():
        async with _client(handler) as client:
            return await service_health_compose(client, service)

    result = run(go())

    assert result["instances"][0]["port"] == port
    assert result["instances"][0]["status"] == "passing"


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
