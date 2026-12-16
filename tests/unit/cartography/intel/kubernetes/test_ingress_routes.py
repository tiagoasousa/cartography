from unittest.mock import MagicMock
from unittest.mock import patch

import pytest
from kubernetes.client.exceptions import ApiException

import cartography.intel.kubernetes.ingress_routes
from cartography.intel.kubernetes.ingress_routes import get_ingress_routes
from cartography.intel.kubernetes.ingress_routes import sync_ingress_routes
from cartography.intel.kubernetes.ingress_routes import transform_ingress_routes
from tests.data.kubernetes.ingress_routes import KUBERNETES_INGRESS_ROUTES_RAW
from tests.data.kubernetes.namespaces import KUBERNETES_CLUSTER_1_NAMESPACES_DATA

NAMESPACE = KUBERNETES_CLUSTER_1_NAMESPACES_DATA[-1]["name"]


def _raw_route(match, services, namespace=NAMESPACE, **route_extra):
    return {
        "apiVersion": "traefik.io/v1alpha1",
        "kind": "IngressRoute",
        "metadata": {
            "name": "route",
            "namespace": namespace,
            "uid": "uid-1",
            "creationTimestamp": "2021-10-07T06:21:40Z",
        },
        "spec": {
            "routes": [
                {
                    "match": match,
                    "services": services,
                    **route_extra,
                }
            ],
        },
    }


def _transform_one(match, services=None, **route_extra):
    [transformed] = transform_ingress_routes(
        [_raw_route(match, services or [{"name": "api-service"}], **route_extra)]
    )
    return transformed


def test_transform_ingress_routes_expands_routes_and_backends():
    [transformed] = transform_ingress_routes(KUBERNETES_INGRESS_ROUTES_RAW)

    assert transformed["uid"] == "ir-uid-001-abcd-1234"
    assert transformed["name"] == "shop-route"
    assert transformed["namespace"] == NAMESPACE
    assert transformed["qualified_name"] == f"{NAMESPACE}/shop-route"
    assert transformed["entry_points"] == ["websecure"]
    assert transformed["host_names"] == ["app.example.com"]
    assert transformed["creation_timestamp"] == 1633587700
    assert transformed["deletion_timestamp"] is None
    assert transformed["backend_service_qualified_names"] == [
        f"{NAMESPACE}/api-service",
        f"{NAMESPACE}/app-service",
    ]
    assert transformed["backend_traefik_services"] == [f"{NAMESPACE}/weighted"]

    # The OR of two path prefixes expands into two clauses; the HostRegexp route
    # stays one clause.
    assert len(transformed["route_matches"]) == 4
    assert transformed["route_hosts"] == [
        "app.example.com",
        "app.example.com",
        "app.example.com",
        r"re:^.+[.]example[.]org$",
    ]
    assert transformed["route_paths"] == ["/api/*", "/app/*", "/static/*", "/health"]
    assert transformed["route_host_regexes"] == [
        r"^(?:app\.example\.com)$",
        r"^(?:app\.example\.com)$",
        r"^(?:app\.example\.com)$",
        r"^(?:.*(?:^.+[.]example[.]org$).*)$",
    ]
    assert transformed["route_path_regexes"] == [
        r"^(?:/api.*)$",
        r"^(?:/app.*)$",
        r"^(?:/static.*)$",
        r"^(?:/health)$",
    ]
    assert transformed["route_backends"] == [
        f"{NAMESPACE}/api-service:8080",
        f"{NAMESPACE}/app-service:http",
        f"{NAMESPACE}/app-service:http",
        f"{NAMESPACE}/api-service:8080",
    ]
    assert transformed["route_traefik_services"] == [
        "",
        f"{NAMESPACE}/weighted",
        f"{NAMESPACE}/weighted",
        "",
    ]
    assert transformed["route_priorities"] == ["20", "", "", ""]
    # Only unparseable conditions are reported as unmodeled; Method() is not modelled.
    assert transformed["route_unmodeled"][0] == ""
    assert transformed["route_unmodeled"][1] == ""
    assert transformed["route_unmodeled"][3] == "Method(`GET`)"


def test_transform_host_regexp_legacy_named_placeholder():
    transformed = _transform_one(
        "HostRegexp(`{subdomain:[a-z]+}.example.com`)",
        [{"name": "api-service"}],
    )

    assert transformed["host_names"] == []
    assert transformed["route_host_regexes"] == [
        r"^(?:.*(?:(?:[a-z]+).example.com).*)$"
    ]
    assert transformed["route_path_regexes"] == [""]
    assert transformed["route_unmodeled"] == [""]


def test_transform_host_wildcard_and_path_exact():
    transformed = _transform_one(
        "Host(`*.example.com`) && Path(`/exact`)",
        [{"name": "api-service"}],
    )

    assert transformed["route_host_regexes"] == [r"^(?:[^.]+\.example\.com)$"]
    assert transformed["route_path_regexes"] == [r"^(?:/exact)$"]
    assert transformed["route_paths"] == ["/exact"]


def test_transform_cross_namespace_service_and_no_port():
    transformed = _transform_one(
        "Host(`app.example.com`)",
        [{"name": "api-service", "namespace": "kube-system"}],
    )

    assert transformed["route_backends"] == ["kube-system/api-service"]
    assert transformed["backend_service_qualified_names"] == ["kube-system/api-service"]


def test_transform_unparseable_match_falls_back_to_unmodeled():
    transformed = _transform_one(
        "Host(`app.example.com`) && !PathPrefix(`/admin`)",
        [{"name": "api-service"}],
    )

    # The host is still extracted so the route is scoped, and the raw match is
    # recorded as unmodeled.
    assert transformed["route_host_regexes"] == [r"^(?:app\.example\.com)$"]
    assert transformed["route_unmodeled"] == [
        "Host(`app.example.com`) && !PathPrefix(`/admin`)"
    ]
    assert transformed["host_names"] == ["app.example.com"]


def test_transform_route_without_match_matches_any_host_and_path():
    transformed = _transform_one("", [{"name": "api-service"}])

    assert transformed["route_host_regexes"] == [""]
    assert transformed["route_path_regexes"] == [""]
    assert transformed["route_hosts"] == [""]
    assert transformed["route_paths"] == [""]
    assert transformed["host_names"] == []


def test_transform_invalid_regexp_is_left_unmodeled():
    transformed = _transform_one(
        "Host(`app.example.com`) && PathRegexp(`^/unclosed[`)",
        [{"name": "api-service"}],
    )

    assert transformed["route_path_regexes"] == [""]
    assert transformed["route_unmodeled"] == ["PathRegexp(`^/unclosed[`)"]


def test_get_ingress_routes_tries_traefik_io_then_legacy_group():
    client = MagicMock()
    client.name = "test-cluster"
    responses = [
        [],
        [{"metadata": {"name": "legacy-route"}}],
    ]

    with patch.object(
        cartography.intel.kubernetes.ingress_routes,
        "list_cluster_custom_objects",
        side_effect=responses,
    ) as mock_list:
        routes = get_ingress_routes(client)

    assert routes == [{"metadata": {"name": "legacy-route"}}]
    assert mock_list.call_args_list[0].kwargs["group"] == "traefik.io"
    assert mock_list.call_args_list[1].kwargs["group"] == "traefik.containo.us"


def test_get_ingress_routes_stops_at_the_first_non_empty_group():
    client = MagicMock()
    client.name = "test-cluster"

    with patch.object(
        cartography.intel.kubernetes.ingress_routes,
        "list_cluster_custom_objects",
        return_value=[{"metadata": {"name": "route"}}],
    ) as mock_list:
        get_ingress_routes(client)

    mock_list.assert_called_once()
    assert mock_list.call_args.kwargs["group"] == "traefik.io"


@pytest.mark.parametrize("status", [401, 403])
@patch.object(cartography.intel.kubernetes.ingress_routes, "cleanup")
@patch.object(cartography.intel.kubernetes.ingress_routes, "load_ingress_routes")
@patch.object(cartography.intel.kubernetes.ingress_routes, "get_ingress_routes")
def test_sync_ingress_routes_skips_load_and_cleanup_on_permission_error(
    mock_get_ingress_routes,
    mock_load_ingress_routes,
    mock_cleanup,
    status,
    caplog,
):
    mock_get_ingress_routes.side_effect = ApiException(status=status)
    client = MagicMock()
    client.name = "test-cluster"

    with caplog.at_level(
        "WARNING", logger="cartography.intel.kubernetes.ingress_routes"
    ):
        sync_ingress_routes(
            neo4j_session=MagicMock(),
            client=client,
            update_tag=1,
            common_job_parameters={"UPDATE_TAG": 1, "CLUSTER_ID": "cid"},
        )

    mock_load_ingress_routes.assert_not_called()
    mock_cleanup.assert_not_called()
    assert any("lacks permission" in r.message for r in caplog.records)


@patch.object(cartography.intel.kubernetes.ingress_routes, "get_ingress_routes")
def test_sync_ingress_routes_propagates_unexpected_api_errors(mock_get_ingress_routes):
    mock_get_ingress_routes.side_effect = ApiException(status=500)

    with pytest.raises(ApiException):
        sync_ingress_routes(
            neo4j_session=MagicMock(),
            client=MagicMock(),
            update_tag=1,
            common_job_parameters={"UPDATE_TAG": 1, "CLUSTER_ID": "cid"},
        )
