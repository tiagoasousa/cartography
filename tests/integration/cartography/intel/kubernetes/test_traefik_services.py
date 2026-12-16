from copy import deepcopy
from unittest.mock import MagicMock
from unittest.mock import patch

import pytest
from kubernetes.client.exceptions import ApiException

import cartography.intel.kubernetes.traefik_services
from cartography.intel.kubernetes.clusters import load_kubernetes_cluster
from cartography.intel.kubernetes.ingress_routes import load_ingress_routes
from cartography.intel.kubernetes.ingress_routes import transform_ingress_routes
from cartography.intel.kubernetes.namespaces import load_namespaces
from cartography.intel.kubernetes.services import load_services
from cartography.intel.kubernetes.traefik_services import load_traefik_services
from cartography.intel.kubernetes.traefik_services import sync_traefik_services
from cartography.intel.kubernetes.traefik_services import transform_traefik_services
from tests.data.kubernetes.clusters import KUBERNETES_CLUSTER_DATA
from tests.data.kubernetes.clusters import KUBERNETES_CLUSTER_IDS
from tests.data.kubernetes.clusters import KUBERNETES_CLUSTER_NAMES
from tests.data.kubernetes.ingress_routes import KUBERNETES_INGRESS_ROUTES_RAW
from tests.data.kubernetes.namespaces import KUBERNETES_CLUSTER_1_NAMESPACES_DATA
from tests.data.kubernetes.services import KUBERNETES_SERVICES_DATA
from tests.data.kubernetes.traefik_services import KUBERNETES_TRAEFIK_SERVICES_RAW
from tests.integration.util import check_nodes
from tests.integration.util import check_rels

TEST_UPDATE_TAG = 123456789


def _create_test_cluster(neo4j_session):
    load_kubernetes_cluster(
        neo4j_session,
        KUBERNETES_CLUSTER_DATA,
        TEST_UPDATE_TAG,
    )
    load_namespaces(
        neo4j_session,
        KUBERNETES_CLUSTER_1_NAMESPACES_DATA,
        update_tag=TEST_UPDATE_TAG,
        cluster_id=KUBERNETES_CLUSTER_IDS[0],
        cluster_name=KUBERNETES_CLUSTER_NAMES[0],
    )
    load_services(
        neo4j_session,
        KUBERNETES_SERVICES_DATA,
        update_tag=TEST_UPDATE_TAG,
        cluster_id=KUBERNETES_CLUSTER_IDS[0],
        cluster_name=KUBERNETES_CLUSTER_NAMES[0],
    )


def _cleanup_test_cluster(neo4j_session):
    for label in [
        "KubernetesIngressRoute",
        "KubernetesTraefikService",
        "KubernetesService",
        "KubernetesNamespace",
        "KubernetesCluster",
    ]:
        neo4j_session.run(f"MATCH (n:{label}) DETACH DELETE n")


def test_traefik_service_relationships(neo4j_session):
    _create_test_cluster(neo4j_session)

    try:
        load_traefik_services(
            neo4j_session,
            transform_traefik_services(KUBERNETES_TRAEFIK_SERVICES_RAW),
            update_tag=TEST_UPDATE_TAG,
            cluster_id=KUBERNETES_CLUSTER_IDS[0],
            cluster_name=KUBERNETES_CLUSTER_NAMES[0],
        )

        assert check_nodes(neo4j_session, "KubernetesTraefikService", ["name"]) == {
            ("weighted",),
            ("mirror",),
            ("inner",),
        }

        assert check_rels(
            neo4j_session,
            "KubernetesTraefikService",
            "name",
            "KubernetesService",
            "name",
            "TARGETS",
            rel_direction_right=True,
        ) == {
            ("weighted", "api-service"),
            ("weighted", "app-service"),
            ("mirror", "api-service"),
            ("mirror", "app-service"),
            ("inner", "api-service"),
        }

        assert check_rels(
            neo4j_session,
            "KubernetesTraefikService",
            "name",
            "KubernetesTraefikService",
            "name",
            "TARGETS",
            rel_direction_right=True,
        ) == {("weighted", "inner")}

        assert check_rels(
            neo4j_session,
            "KubernetesCluster",
            "name",
            "KubernetesTraefikService",
            "name",
            "RESOURCE",
            rel_direction_right=True,
        ) == {
            (KUBERNETES_CLUSTER_NAMES[0], "weighted"),
            (KUBERNETES_CLUSTER_NAMES[0], "mirror"),
            (KUBERNETES_CLUSTER_NAMES[0], "inner"),
        }

        assert check_rels(
            neo4j_session,
            "KubernetesNamespace",
            "name",
            "KubernetesTraefikService",
            "name",
            "CONTAINS",
            rel_direction_right=True,
        ) == {
            ("my-namespace", "weighted"),
            ("my-namespace", "mirror"),
            ("my-namespace", "inner"),
        }
    finally:
        _cleanup_test_cluster(neo4j_session)


def test_ingress_route_targets_traefik_service(neo4j_session):
    _create_test_cluster(neo4j_session)

    try:
        load_traefik_services(
            neo4j_session,
            transform_traefik_services(KUBERNETES_TRAEFIK_SERVICES_RAW),
            update_tag=TEST_UPDATE_TAG,
            cluster_id=KUBERNETES_CLUSTER_IDS[0],
            cluster_name=KUBERNETES_CLUSTER_NAMES[0],
        )
        load_ingress_routes(
            neo4j_session,
            transform_ingress_routes(KUBERNETES_INGRESS_ROUTES_RAW),
            update_tag=TEST_UPDATE_TAG,
            cluster_id=KUBERNETES_CLUSTER_IDS[0],
            cluster_name=KUBERNETES_CLUSTER_NAMES[0],
        )

        assert check_rels(
            neo4j_session,
            "KubernetesIngressRoute",
            "name",
            "KubernetesTraefikService",
            "name",
            "TARGETS",
            rel_direction_right=True,
        ) == {("shop-route", "weighted")}
    finally:
        _cleanup_test_cluster(neo4j_session)


def test_traefik_service_relationships_are_cluster_scoped(neo4j_session):
    """A TraefikService must not link to a same-named Service in another cluster."""
    _create_test_cluster(neo4j_session)

    try:
        other_cluster_id = KUBERNETES_CLUSTER_IDS[1]
        other_cluster_name = KUBERNETES_CLUSTER_NAMES[1]
        load_services(
            neo4j_session,
            deepcopy(KUBERNETES_SERVICES_DATA),
            update_tag=TEST_UPDATE_TAG,
            cluster_id=other_cluster_id,
            cluster_name=other_cluster_name,
        )

        load_traefik_services(
            neo4j_session,
            transform_traefik_services(KUBERNETES_TRAEFIK_SERVICES_RAW),
            update_tag=TEST_UPDATE_TAG,
            cluster_id=other_cluster_id,
            cluster_name=other_cluster_name,
        )

        assert check_rels(
            neo4j_session,
            "KubernetesTraefikService",
            "name",
            "KubernetesService",
            "name",
            "TARGETS",
            rel_direction_right=True,
        ) == {
            ("weighted", "api-service"),
            ("weighted", "app-service"),
            ("mirror", "api-service"),
            ("mirror", "app-service"),
            ("inner", "api-service"),
        }
        assert (
            neo4j_session.run(
                "MATCH (t:KubernetesTraefikService)-[:TARGETS]->(s:KubernetesService) "
                "WHERE t.cluster_name <> s.cluster_name RETURN count(*) AS n"
            ).single()["n"]
            == 0
        )
    finally:
        _cleanup_test_cluster(neo4j_session)


@patch.object(cartography.intel.kubernetes.traefik_services, "get_traefik_services")
def test_sync_traefik_services_cleans_up_stale_nodes_and_rels(
    mock_get_traefik_services,
    neo4j_session,
):
    _create_test_cluster(neo4j_session)

    try:
        namespace = KUBERNETES_CLUSTER_1_NAMESPACES_DATA[-1]["name"]
        common_job_parameters = {
            "UPDATE_TAG": TEST_UPDATE_TAG,
            "CLUSTER_ID": KUBERNETES_CLUSTER_IDS[0],
        }
        k8s_client = MagicMock()
        k8s_client.name = KUBERNETES_CLUSTER_NAMES[0]

        stale_raw = deepcopy(KUBERNETES_TRAEFIK_SERVICES_RAW) + [
            {
                "apiVersion": "traefik.io/v1alpha1",
                "kind": "TraefikService",
                "metadata": {
                    "name": "stale-ts",
                    "namespace": namespace,
                    "uid": "ts-uid-stale-1",
                    "creationTimestamp": "2021-10-07T06:21:40Z",
                },
                "spec": {
                    "weighted": {
                        "services": [{"name": "api-service", "port": 8080, "weight": 1}]
                    }
                },
            }
        ]
        mock_get_traefik_services.return_value = stale_raw

        sync_traefik_services(
            neo4j_session=neo4j_session,
            client=k8s_client,
            update_tag=TEST_UPDATE_TAG,
            common_job_parameters=common_job_parameters,
        )

        assert check_nodes(neo4j_session, "KubernetesTraefikService", ["name"]) == {
            ("weighted",),
            ("mirror",),
            ("inner",),
            ("stale-ts",),
        }

        next_update_tag = TEST_UPDATE_TAG + 1
        common_job_parameters["UPDATE_TAG"] = next_update_tag
        mock_get_traefik_services.return_value = deepcopy(
            KUBERNETES_TRAEFIK_SERVICES_RAW
        )

        sync_traefik_services(
            neo4j_session=neo4j_session,
            client=k8s_client,
            update_tag=next_update_tag,
            common_job_parameters=common_job_parameters,
        )

        assert check_nodes(neo4j_session, "KubernetesTraefikService", ["name"]) == {
            ("weighted",),
            ("mirror",),
            ("inner",),
        }
        assert check_rels(
            neo4j_session,
            "KubernetesTraefikService",
            "name",
            "KubernetesTraefikService",
            "name",
            "TARGETS",
            rel_direction_right=True,
        ) == {("weighted", "inner")}
    finally:
        _cleanup_test_cluster(neo4j_session)


@pytest.mark.parametrize("status", [401, 403])
@patch.object(cartography.intel.kubernetes.traefik_services, "get_traefik_services")
def test_sync_traefik_services_preserves_existing_data_on_permission_error(
    mock_get_traefik_services,
    status,
    neo4j_session,
):
    _create_test_cluster(neo4j_session)

    try:
        load_traefik_services(
            neo4j_session,
            transform_traefik_services(KUBERNETES_TRAEFIK_SERVICES_RAW),
            update_tag=TEST_UPDATE_TAG,
            cluster_id=KUBERNETES_CLUSTER_IDS[0],
            cluster_name=KUBERNETES_CLUSTER_NAMES[0],
        )

        mock_get_traefik_services.side_effect = ApiException(status=status)
        k8s_client = MagicMock()
        k8s_client.name = KUBERNETES_CLUSTER_NAMES[0]

        sync_traefik_services(
            neo4j_session=neo4j_session,
            client=k8s_client,
            update_tag=TEST_UPDATE_TAG + 1,
            common_job_parameters={
                "UPDATE_TAG": TEST_UPDATE_TAG + 1,
                "CLUSTER_ID": KUBERNETES_CLUSTER_IDS[0],
            },
        )

        assert check_nodes(neo4j_session, "KubernetesTraefikService", ["name"]) == {
            ("weighted",),
            ("mirror",),
            ("inner",),
        }
    finally:
        _cleanup_test_cluster(neo4j_session)
