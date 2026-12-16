import logging
from typing import Any

import neo4j
from kubernetes.client.exceptions import ApiException

from cartography.client.core.tx import load
from cartography.graph.job import GraphJob
from cartography.intel.kubernetes.util import get_epoch
from cartography.intel.kubernetes.util import get_qualified_resource_name
from cartography.intel.kubernetes.util import K8sClient
from cartography.intel.kubernetes.util import list_cluster_custom_objects
from cartography.intel.kubernetes.util import parse_rfc3339
from cartography.models.kubernetes.traefik_services import (
    KubernetesTraefikServiceSchema,
)
from cartography.util import timeit

logger = logging.getLogger(__name__)

# Traefik v2.10+ and v3 serve traefik.io/v1alpha1, older installs serve
# traefik.containo.us/v1alpha1. Only one of the two is installed on a cluster.
TRAEFIK_SERVICE_API_VERSIONS = (
    ("traefik.io", "v1alpha1"),
    ("traefik.containo.us", "v1alpha1"),
)
TRAEFIK_SERVICES_PLURAL = "traefikservices"


def _backend_ref(
    item: dict[str, Any], namespace: str, suffix: str
) -> tuple[str, str, str]:
    """Return (kind, qualified backend ref, display label) for one backend entry."""
    kind = item.get("kind") or "Service"
    name = item.get("name")
    if not name:
        return "", "", ""
    backend_namespace = item.get("namespace") or namespace
    ref = get_qualified_resource_name(backend_namespace, name)
    port = item.get("port")
    if port is not None and str(port) != "":
        ref = f"{ref}:{port}"
    label = f"{ref} ({suffix})" if suffix else ref
    return kind, ref, label


def _weighted_backends(
    weighted: dict[str, Any],
) -> list[tuple[dict[str, Any], str]]:
    entries = []
    for item in weighted.get("services") or []:
        weight = item.get("weight")
        suffix = f"weight {weight}" if weight is not None else ""
        entries.append((item, suffix))
    return entries


def _mirroring_backends(
    mirroring: dict[str, Any],
) -> list[tuple[dict[str, Any], str]]:
    entries = [(mirroring, "")]
    for item in mirroring.get("mirrors") or []:
        percent = item.get("percent")
        suffix = f"{percent}%" if percent is not None else ""
        entries.append((item, suffix))
    return entries


def _service_backends(
    spec: dict[str, Any], namespace: str
) -> tuple[str, list[str], list[str], list[str], list[str]]:
    """Return (service_type, display backends, unmodeled notes, Service refs, TraefikService refs)."""
    weighted = spec.get("weighted")
    if isinstance(weighted, dict):
        service_type = "weighted"
        entries = _weighted_backends(weighted)
    else:
        mirroring = spec.get("mirroring")
        if not isinstance(mirroring, dict):
            return "", [], [], [], []
        service_type = "mirroring"
        entries = _mirroring_backends(mirroring)

    backends: list[str] = []
    notes: list[str] = []
    service_refs: list[str] = []
    traefik_service_refs: list[str] = []
    for item, suffix in entries:
        kind, ref, label = _backend_ref(item, namespace, suffix)
        if not kind:
            continue
        backends.append(label)
        if kind == "Service":
            service_refs.append(ref.rsplit(":", 1)[0] if ":" in ref else ref)
        elif kind == "TraefikService":
            traefik_service_refs.append(ref.rsplit(":", 1)[0] if ":" in ref else ref)
        else:
            notes.append(f"{kind}({item.get('name')})")
    return (
        service_type,
        backends,
        notes,
        sorted(set(service_refs)),
        sorted(set(traefik_service_refs)),
    )


def transform_traefik_services(
    traefik_services: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    transformed: list[dict[str, Any]] = []
    for traefik_service in traefik_services:
        metadata = traefik_service.get("metadata", {})
        spec = traefik_service.get("spec", {}) or {}
        namespace = metadata["namespace"]
        name = metadata["name"]
        (
            service_type,
            backends,
            notes,
            service_refs,
            traefik_service_refs,
        ) = _service_backends(spec, namespace)
        transformed.append(
            {
                "uid": metadata["uid"],
                "name": name,
                "namespace": namespace,
                "qualified_name": get_qualified_resource_name(namespace, name),
                "service_type": service_type,
                "backends": backends,
                "unmodeled": notes,
                "backend_service_qualified_names": service_refs,
                "backend_traefik_services": traefik_service_refs,
                "creation_timestamp": get_epoch(
                    parse_rfc3339(metadata.get("creationTimestamp"))
                ),
                "deletion_timestamp": get_epoch(
                    parse_rfc3339(metadata.get("deletionTimestamp"))
                ),
            }
        )
    return transformed


@timeit
def get_traefik_services(client: K8sClient) -> list[dict[str, Any]]:
    for group, version in TRAEFIK_SERVICE_API_VERSIONS:
        traefik_services = list_cluster_custom_objects(
            client,
            group=group,
            version=version,
            plural=TRAEFIK_SERVICES_PLURAL,
        )
        if traefik_services:
            return traefik_services
    return []


@timeit
def load_traefik_services(
    neo4j_session: neo4j.Session,
    traefik_services: list[dict[str, Any]],
    update_tag: int,
    cluster_id: str,
    cluster_name: str,
) -> None:
    load(
        neo4j_session,
        KubernetesTraefikServiceSchema(),
        traefik_services,
        lastupdated=update_tag,
        CLUSTER_ID=cluster_id,
        CLUSTER_NAME=cluster_name,
    )


@timeit
def cleanup(session: neo4j.Session, common_job_parameters: dict[str, Any]) -> None:
    GraphJob.from_node_schema(
        KubernetesTraefikServiceSchema(), common_job_parameters
    ).run(session)


@timeit
def sync_traefik_services(
    neo4j_session: neo4j.Session,
    client: K8sClient,
    update_tag: int,
    common_job_parameters: dict[str, Any],
) -> None:
    try:
        raw_traefik_services = get_traefik_services(client)
    except ApiException as err:
        if err.status in (401, 403):
            # Skipping load + cleanup is intentional: if the operator previously
            # granted these verbs and later revoked them, running cleanup would
            # wipe the existing KubernetesTraefikService subgraph for this cluster.
            logger.warning(
                "Cartography lacks permission to list Traefik TraefikServices on "
                "cluster %s (status %s). Skipping TraefikService sync and preserving "
                "previously synced data. Grant `list traefikservices` in the "
                "traefik.io group to enable ingestion.",
                client.name,
                err.status,
            )
            return
        raise

    traefik_services = transform_traefik_services(raw_traefik_services)
    load_traefik_services(
        neo4j_session,
        traefik_services,
        update_tag=update_tag,
        cluster_id=common_job_parameters["CLUSTER_ID"],
        cluster_name=client.name,
    )
    cleanup(neo4j_session, common_job_parameters)
