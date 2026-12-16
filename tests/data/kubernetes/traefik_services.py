from tests.data.kubernetes.namespaces import KUBERNETES_CLUSTER_1_NAMESPACES_DATA

_NAMESPACE = KUBERNETES_CLUSTER_1_NAMESPACES_DATA[-1]["name"]

KUBERNETES_TRAEFIK_SERVICES_RAW = [
    {
        "apiVersion": "traefik.io/v1alpha1",
        "kind": "TraefikService",
        "metadata": {
            "name": "weighted",
            "namespace": _NAMESPACE,
            "uid": "ts-uid-001-abcd-1234",
            "creationTimestamp": "2021-10-07T06:21:40Z",
        },
        "spec": {
            "weighted": {
                "services": [
                    {"name": "api-service", "port": 8080, "weight": 1},
                    {"name": "app-service", "port": 8080, "weight": 2},
                    {"name": "inner", "kind": "TraefikService", "weight": 1},
                ],
            },
        },
    },
    {
        "apiVersion": "traefik.io/v1alpha1",
        "kind": "TraefikService",
        "metadata": {
            "name": "mirror",
            "namespace": _NAMESPACE,
            "uid": "ts-uid-002-abcd-1234",
            "creationTimestamp": "2021-10-07T06:21:40Z",
        },
        "spec": {
            "mirroring": {
                "name": "api-service",
                "port": 8080,
                "mirrors": [
                    {"name": "app-service", "port": 8080, "percent": 10},
                ],
            },
        },
    },
    {
        "apiVersion": "traefik.io/v1alpha1",
        "kind": "TraefikService",
        "metadata": {
            "name": "inner",
            "namespace": _NAMESPACE,
            "uid": "ts-uid-003-abcd-1234",
            "creationTimestamp": "2021-10-07T06:21:40Z",
        },
        "spec": {
            "weighted": {
                "services": [
                    {"name": "api-service", "port": 8080, "weight": 1},
                ],
            },
        },
    },
]
