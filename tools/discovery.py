import httpx

from audit import audited
from k8s import k8s_client
from settings import K8S_NAMESPACE


@audited
async def get_service_health(service: str) -> dict:
    """Check a service's instances and readiness as Kubernetes sees them
    (EndpointSlices + pods): one entry per pod with ready status and restarts."""
    async with k8s_client() as client:
        return await service_health(client, K8S_NAMESPACE, service)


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
