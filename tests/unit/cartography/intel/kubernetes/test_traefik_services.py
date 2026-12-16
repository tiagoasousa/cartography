from unittest.mock import MagicMock
from unittest.mock import patch

import pytest
from kubernetes.client.exceptions import ApiException

import cartography.intel.kubernetes.traefik_services
from cartography.intel.kubernetes.traefik_services import get_traefik_services
from cartography.intel.kubernetes.traefik_services import sync_traefik_services
from cartography.intel.kubernetes.traefik_services import transform_traefik_services
from tests.data.kubernetes.namespaces import KUBERNETES_CLUSTER_1_NAMESPACES_DATA
from tests.data.kubernetes.traefik_services import KUBERNETES_TRAEFIK_SERVICES_RAW

NAMESPACE = KUBERNETES_CLUSTER_1_NAMESPACES_DATA[-1]["name"]


def test_transform_weighted_traefik_service():
    weighted, _, _ = transform_traefik_services(KUBERNETES_TRAEFIK_SERVICES_RAW)

    assert weighted["uid"] == "ts-uid-001-abcd-1234"
    assert weighted["name"] == "weighted"
    assert weighted["namespace"] == NAMESPACE
    assert weighted["qualified_name"] == f"{NAMESPACE}/weighted"
    assert weighted["service_type"] == "weighted"
    assert weighted["creation_timestamp"] == 1633587700
    assert weighted["deletion_timestamp"] is None
    assert weighted["backends"] == [
        f"{NAMESPACE}/api-service:8080 (weight 1)",
        f"{NAMESPACE}/app-service:8080 (weight 2)",
        f"{NAMESPACE}/inner (weight 1)",
    ]
    assert weighted["backend_service_qualified_names"] == [
        f"{NAMESPACE}/api-service",
        f"{NAMESPACE}/app-service",
    ]
    assert weighted["backend_traefik_services"] == [f"{NAMESPACE}/inner"]
    assert weighted["unmodeled"] == []


def test_transform_mirroring_traefik_service():
    _, mirror, _ = transform_traefik_services(KUBERNETES_TRAEFIK_SERVICES_RAW)

    assert mirror["service_type"] == "mirroring"
    assert mirror["backends"] == [
        f"{NAMESPACE}/api-service:8080",
        f"{NAMESPACE}/app-service:8080 (10%)",
    ]
    assert mirror["backend_service_qualified_names"] == [
        f"{NAMESPACE}/api-service",
        f"{NAMESPACE}/app-service",
    ]
    assert mirror["backend_traefik_services"] == []


def test_transform_records_unknown_backend_kind_as_unmodeled():
    raw = [
        {
            "apiVersion": "traefik.io/v1alpha1",
            "kind": "TraefikService",
            "metadata": {
                "name": "odd",
                "namespace": NAMESPACE,
                "uid": "ts-uid-odd",
                "creationTimestamp": "2021-10-07T06:21:40Z",
            },
            "spec": {
                "weighted": {
                    "services": [
                        {"name": "some-service", "port": 80, "weight": 1},
                        {"name": "other", "kind": "Other", "weight": 1},
                    ]
                }
            },
        }
    ]

    [odd] = transform_traefik_services(raw)

    assert odd["backends"] == [
        f"{NAMESPACE}/some-service:80 (weight 1)",
        f"{NAMESPACE}/other (weight 1)",
    ]
    assert odd["backend_service_qualified_names"] == [f"{NAMESPACE}/some-service"]
    assert odd["unmodeled"] == ["Other(other)"]


def test_get_traefik_services_tries_traefik_io_then_legacy_group():
    client = MagicMock()
    client.name = "test-cluster"
    responses = [
        [],
        [{"metadata": {"name": "legacy-ts"}}],
    ]

    with patch.object(
        cartography.intel.kubernetes.traefik_services,
        "list_cluster_custom_objects",
        side_effect=responses,
    ) as mock_list:
        services = get_traefik_services(client)

    assert services == [{"metadata": {"name": "legacy-ts"}}]
    assert mock_list.call_args_list[0].kwargs["group"] == "traefik.io"
    assert mock_list.call_args_list[1].kwargs["group"] == "traefik.containo.us"


@pytest.mark.parametrize("status", [401, 403])
@patch.object(cartography.intel.kubernetes.traefik_services, "cleanup")
@patch.object(cartography.intel.kubernetes.traefik_services, "load_traefik_services")
@patch.object(cartography.intel.kubernetes.traefik_services, "get_traefik_services")
def test_sync_traefik_services_skips_load_and_cleanup_on_permission_error(
    mock_get_traefik_services,
    mock_load_traefik_services,
    mock_cleanup,
    status,
    caplog,
):
    mock_get_traefik_services.side_effect = ApiException(status=status)
    client = MagicMock()
    client.name = "test-cluster"

    with caplog.at_level(
        "WARNING", logger="cartography.intel.kubernetes.traefik_services"
    ):
        sync_traefik_services(
            neo4j_session=MagicMock(),
            client=client,
            update_tag=1,
            common_job_parameters={"UPDATE_TAG": 1, "CLUSTER_ID": "cid"},
        )

    mock_load_traefik_services.assert_not_called()
    mock_cleanup.assert_not_called()
    assert any("lacks permission" in r.message for r in caplog.records)


@patch.object(cartography.intel.kubernetes.traefik_services, "get_traefik_services")
def test_sync_traefik_services_propagates_unexpected_api_errors(
    mock_get_traefik_services,
):
    mock_get_traefik_services.side_effect = ApiException(status=500)

    with pytest.raises(ApiException):
        sync_traefik_services(
            neo4j_session=MagicMock(),
            client=MagicMock(),
            update_tag=1,
            common_job_parameters={"UPDATE_TAG": 1, "CLUSTER_ID": "cid"},
        )
