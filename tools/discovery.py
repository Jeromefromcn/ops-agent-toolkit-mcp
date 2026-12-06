import httpx

import settings
from audit import audited
from k8s import k8s_client
from settings import COMPOSE_SERVICE_PORTS, HEALTH_TIMEOUT_SECONDS, K8S_NAMESPACE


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


def compose_client() -> httpx.AsyncClient:
    """AsyncClient for compose service DNS, with the short health timeout."""
    return httpx.AsyncClient(timeout=HEALTH_TIMEOUT_SECONDS)


async def service_health_compose(client: httpx.AsyncClient, service: str) -> dict:
    """One health instance per compose service, from its Actuator endpoint."""
    port = COMPOSE_SERVICE_PORTS.get(service)
    if port is None:
        return {
            "service": service,
            "registered": False,
            "source": "compose",
            "instance_count": 0,
            "note": "not a known compose service",
        }

    error = None
    status = "critical"
    try:
        resp = await client.get(f"http://{service}:{port}/actuator/health")
    except httpx.HTTPError as exc:
        # Connection refused and timeouts both land here.
        error = str(exc)
    else:
        if resp.status_code == 200:
            try:
                body = resp.json()
            except ValueError:
                body = None
            if isinstance(body, dict) and body.get("status") == "UP":
                status = "passing"

    instance = {
        "pod": service,
        "node": "local",
        "address": service,
        "port": port,
        "status": status,
        "restart_count": None,
    }
    if error is not None:
        instance["error"] = error

    return {
        "service": service,
        "registered": True,
        "source": "compose",
        "instance_count": 1,
        "healthy_instance_count": 1 if status == "passing" else 0,
        "instances": [instance],
    }


async def service_health(client: httpx.AsyncClient, namespace: str, service: str) -> dict:
    slices_resp = await client.get(
        f"/apis/discovery.k8s.io/v1/namespaces/{namespace}/endpointslices",
        params={"labelSelector": f"kubernetes.io/service-name={service}"},
    )
    slices_resp.raise_for_status()
    slices = slices_resp.json().get("items", [])
    if not slices:
        return {"service": service, "registered": False, "source": "kubernetes", "instance_count": 0}

    pods_resp = await client.get(f"/api/v1/namespaces/{namespace}/pods")
    pods_resp.raise_for_status()
    pods = {p["metadata"]["name"]: p for p in pods_resp.json().get("items", [])}

    instances = []
    for s in slices:
        port = (s.get("ports") or [{}])[0].get("port")
        for ep in s.get("endpoints") or []:
            name = (ep.get("targetRef") or {}).get("name")
            statuses = pods.get(name, {}).get("status", {}).get("containerStatuses", [])
            instances.append(
                {
                    "pod": name,
                    "node": ep.get("nodeName"),
                    "address": (ep.get("addresses") or [None])[0],
                    "port": port,
                    "status": "passing" if (ep.get("conditions") or {}).get("ready") else "critical",
                    "restart_count": sum(cs.get("restartCount", 0) for cs in statuses),
                }
            )
    instances.sort(key=lambda i: i["pod"] or "")

    return {
        "service": service,
        "registered": True,
        "source": "kubernetes",
        "instance_count": len(instances),
        "healthy_instance_count": sum(1 for i in instances if i["status"] == "passing"),
        "instances": instances,
    }
