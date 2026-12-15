from tests.data.kubernetes.namespaces import KUBERNETES_CLUSTER_1_NAMESPACES_DATA

_NAMESPACE = KUBERNETES_CLUSTER_1_NAMESPACES_DATA[-1]["name"]

KUBERNETES_INGRESS_ROUTES_RAW = [
    {
        "apiVersion": "traefik.io/v1alpha1",
        "kind": "IngressRoute",
        "metadata": {
            "name": "shop-route",
            "namespace": _NAMESPACE,
            "uid": "ir-uid-001-abcd-1234",
            "creationTimestamp": "2021-10-07T06:21:40Z",
        },
        "spec": {
            "entryPoints": ["websecure"],
            "routes": [
                {
                    "match": "Host(`app.example.com`) && PathPrefix(`/api`)",
                    "kind": "Rule",
                    "priority": 20,
                    "services": [{"name": "api-service", "port": 8080}],
                },
                {
                    "match": "Host(`app.example.com`) && (PathPrefix(`/app`) || PathPrefix(`/static`))",
                    "services": [
                        {"name": "app-service", "port": "http"},
                        {"name": "weighted", "kind": "TraefikService"},
                    ],
                },
                {
                    "match": "HostRegexp(`^.+[.]example[.]org$`) && Method(`GET`) && Path(`/health`)",
                    "services": [{"name": "api-service", "port": 8080}],
                },
            ],
        },
    },
]
