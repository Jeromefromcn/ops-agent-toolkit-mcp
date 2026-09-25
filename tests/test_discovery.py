import asyncio

import httpx
import pytest

from tools.discovery import service_health


def _client(slices, pods, status=200):
    def handler(request: httpx.Request) -> httpx.Response:
        if status != 200:
            return httpx.Response(status, json={"message": "forbidden"})
        if request.url.path.endswith("/endpointslices"):
            assert request.url.params["labelSelector"] == "kubernetes.io/service-name=customers-service"
            return httpx.Response(200, json={"items": slices})
        if request.url.path.endswith("/pods"):
            return httpx.Response(200, json={"items": pods})
        return httpx.Response(404)

    return httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://k8s.test")


def _pod(name, restarts):
    return {"metadata": {"name": name}, "status": {"containerStatuses": [{"restartCount": restarts}]}}


def _endpoint(name, ip, ready):
    return {
        "addresses": [ip],
        "conditions": {"ready": ready},
        "nodeName": "vps-oracle2",
        "targetRef": {"kind": "Pod", "name": name},
    }


def run(coro):
    return asyncio.run(coro)


def test_reports_each_instance_with_readiness_and_restarts():
    slices = [{"ports": [{"port": 8081}], "endpoints": [
        _endpoint("customers-b", "10.42.1.2", True),
        _endpoint("customers-a", "10.42.1.1", False),
    ]}]
    pods = [_pod("customers-a", 3), _pod("customers-b", 0), _pod("unrelated", 9)]

    async def go():
        async with _client(slices, pods) as c:
            return await service_health(c, "lab-environment", "customers-service")

    result = run(go())

    assert result["registered"] is True
    assert result["source"] == "kubernetes"
    assert result["instance_count"] == 2
    assert result["healthy_instance_count"] == 1
    assert result["instances"] == [
        {"pod": "customers-a", "node": "vps-oracle2", "address": "10.42.1.1", "port": 8081,
         "status": "critical", "restart_count": 3},
        {"pod": "customers-b", "node": "vps-oracle2", "address": "10.42.1.2", "port": 8081,
         "status": "passing", "restart_count": 0},
    ]


def test_scaled_to_zero_is_registered_with_no_instances():
    slices = [{"ports": [{"port": 8081}], "endpoints": None}]

    async def go():
        async with _client(slices, []) as c:
            return await service_health(c, "lab-environment", "customers-service")

    result = run(go())

    assert result["registered"] is True
    assert result["instance_count"] == 0
    assert result["healthy_instance_count"] == 0


def test_unknown_service_is_not_registered():
    async def go():
        async with _client([], []) as c:
            return await service_health(c, "lab-environment", "customers-service")

    assert run(go()) == {"service": "customers-service", "registered": False,
                         "source": "kubernetes", "instance_count": 0}


def test_api_error_raises_instead_of_reporting_unregistered():
    async def go():
        async with _client([], [], status=403) as c:
            return await service_health(c, "lab-environment", "customers-service")

    with pytest.raises(httpx.HTTPStatusError):
        run(go())
