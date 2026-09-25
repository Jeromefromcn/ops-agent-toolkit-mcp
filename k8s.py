import httpx

from settings import HTTP_TIMEOUT_SECONDS, K8S_API_URL, K8S_SA_DIR


def k8s_client() -> httpx.AsyncClient:
    """AsyncClient for the in-cluster Kubernetes API, authenticated with the
    pod's service account token."""
    with open(f"{K8S_SA_DIR}/token") as f:
        token = f.read().strip()
    return httpx.AsyncClient(
        base_url=K8S_API_URL,
        headers={"Authorization": f"Bearer {token}"},
        verify=f"{K8S_SA_DIR}/ca.crt",
        timeout=HTTP_TIMEOUT_SECONDS,
    )
