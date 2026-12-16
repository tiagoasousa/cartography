from dataclasses import dataclass

from cartography.models.core.common import PropertyRef
from cartography.models.core.nodes import CartographyNodeProperties
from cartography.models.core.nodes import CartographyNodeSchema
from cartography.models.core.relationships import CartographyRelProperties
from cartography.models.core.relationships import CartographyRelSchema
from cartography.models.core.relationships import LinkDirection
from cartography.models.core.relationships import make_target_node_matcher
from cartography.models.core.relationships import OtherRelationships
from cartography.models.core.relationships import TargetNodeMatcher


@dataclass(frozen=True)
class KubernetesIngressRouteNodeProperties(CartographyNodeProperties):
    id: PropertyRef = PropertyRef("uid", description="UID of the IngressRoute.")
    name: PropertyRef = PropertyRef(
        "name", extra_index=True, description="Name of the IngressRoute."
    )
    namespace: PropertyRef = PropertyRef(
        "namespace",
        extra_index=True,
        description="The Kubernetes namespace where this IngressRoute is deployed.",
    )
    qualified_name: PropertyRef = PropertyRef(
        "qualified_name",
        extra_index=True,
        description="`<namespace>/<name>` identifier of the IngressRoute.",
    )
    entry_points: PropertyRef = PropertyRef(
        "entry_points",
        description="The Traefik entry points (`spec.entryPoints`) the routes are attached to.",
    )
    host_names: PropertyRef = PropertyRef(
        "host_names",
        description="Lowercased `Host()` hostnames named by the routes, for hostname lookups.",
    )
    route_matches: PropertyRef = PropertyRef(
        "route_matches",
        description="Raw Traefik rule `match` expression per route clause, aligned by index.",
    )
    route_hosts: PropertyRef = PropertyRef(
        "route_hosts",
        description="Host conditions of each route clause in display form, joined by '|'. Empty entry means no host condition (matches any host).",
    )
    route_paths: PropertyRef = PropertyRef(
        "route_paths",
        description="Path conditions of each route clause in display form (`/api/*` for a prefix, `/exact`, `re:<pattern>`), joined by '|'. Empty entry means no path condition (matches any path).",
    )
    route_host_regexes: PropertyRef = PropertyRef(
        "route_host_regexes",
        description="Anchored lowercase regex of each route clause's host conditions, aligned by index. Empty entry matches any host. Compare against `toLower(hostname)`.",
    )
    route_path_regexes: PropertyRef = PropertyRef(
        "route_path_regexes",
        description="Anchored regex of each route clause's path conditions, aligned by index. Empty entry matches any path. Compare against the request path.",
    )
    route_backends: PropertyRef = PropertyRef(
        "route_backends",
        description="Backend service references of each route clause as `<namespace>/<name>[:<port>]`, joined by '|'. Aligned by index.",
    )
    route_traefik_services: PropertyRef = PropertyRef(
        "route_traefik_services",
        description="TraefikService backend references of each route clause as `<namespace>/<name>[:<port>]`, joined by '|'. Aligned by index.",
    )
    route_priorities: PropertyRef = PropertyRef(
        "route_priorities",
        description="Explicit `spec.routes[].priority` of each route clause, aligned by index. Empty entry means the priority is not set.",
    )
    route_unmodeled: PropertyRef = PropertyRef(
        "route_unmodeled",
        description="Conditions of each route clause that are not modelled as host or path matchers (`Method`, `Headers`, `Query`, `ClientIP`, unparseable rules), joined by '|'. Empty entry means every condition is modelled.",
    )
    backend_service_qualified_names: PropertyRef = PropertyRef(
        "backend_service_qualified_names",
        description="`<namespace>/<name>` of the services the routes forward to, used to link the IngressRoute to its `KubernetesService` backends.",
    )
    backend_traefik_services: PropertyRef = PropertyRef(
        "backend_traefik_services",
        description="`<namespace>/<name>` of the TraefikServices the routes forward to, used to link the IngressRoute to its `KubernetesTraefikService` backends.",
    )
    creation_timestamp: PropertyRef = PropertyRef(
        "creation_timestamp",
        description="Epoch seconds of `metadata.creationTimestamp`.",
    )
    deletion_timestamp: PropertyRef = PropertyRef(
        "deletion_timestamp",
        description="Epoch seconds of `metadata.deletionTimestamp`.",
    )
    cluster_name: PropertyRef = PropertyRef(
        "CLUSTER_NAME",
        set_in_kwargs=True,
        extra_index=True,
        description="Name of the Kubernetes cluster where this IngressRoute is deployed.",
    )
    lastupdated: PropertyRef = PropertyRef("lastupdated", set_in_kwargs=True)


@dataclass(frozen=True)
class KubernetesIngressRouteToKubernetesClusterRelProperties(CartographyRelProperties):
    lastupdated: PropertyRef = PropertyRef("lastupdated", set_in_kwargs=True)


@dataclass(frozen=True)
class KubernetesIngressRouteToKubernetesClusterRel(CartographyRelSchema):
    """Links a cluster to one of its IngressRoutes."""

    target_node_label: str = "KubernetesCluster"
    target_node_matcher: TargetNodeMatcher = make_target_node_matcher(
        {"id": PropertyRef("CLUSTER_ID", set_in_kwargs=True)}
    )
    direction: LinkDirection = LinkDirection.INWARD
    rel_label: str = "RESOURCE"
    properties: KubernetesIngressRouteToKubernetesClusterRelProperties = (
        KubernetesIngressRouteToKubernetesClusterRelProperties()
    )


@dataclass(frozen=True)
class KubernetesIngressRouteToKubernetesNamespaceRelProperties(
    CartographyRelProperties
):
    lastupdated: PropertyRef = PropertyRef("lastupdated", set_in_kwargs=True)


@dataclass(frozen=True)
class KubernetesIngressRouteToKubernetesNamespaceRel(CartographyRelSchema):
    """Links a namespace to an IngressRoute it contains."""

    target_node_label: str = "KubernetesNamespace"
    target_node_matcher: TargetNodeMatcher = make_target_node_matcher(
        {
            "cluster_name": PropertyRef("CLUSTER_NAME", set_in_kwargs=True),
            "name": PropertyRef("namespace"),
        }
    )
    direction: LinkDirection = LinkDirection.INWARD
    rel_label: str = "CONTAINS"
    properties: KubernetesIngressRouteToKubernetesNamespaceRelProperties = (
        KubernetesIngressRouteToKubernetesNamespaceRelProperties()
    )


@dataclass(frozen=True)
class KubernetesIngressRouteToKubernetesServiceRelProperties(CartographyRelProperties):
    lastupdated: PropertyRef = PropertyRef("lastupdated", set_in_kwargs=True)


@dataclass(frozen=True)
class KubernetesIngressRouteToKubernetesServiceRel(CartographyRelSchema):
    """Links an IngressRoute to a Kubernetes service its routes forward to."""

    target_node_label: str = "KubernetesService"
    target_node_matcher: TargetNodeMatcher = make_target_node_matcher(
        {
            "cluster_name": PropertyRef("CLUSTER_NAME", set_in_kwargs=True),
            "qualified_name": PropertyRef(
                "backend_service_qualified_names", one_to_many=True
            ),
        }
    )
    direction: LinkDirection = LinkDirection.OUTWARD
    rel_label: str = "TARGETS"
    properties: KubernetesIngressRouteToKubernetesServiceRelProperties = (
        KubernetesIngressRouteToKubernetesServiceRelProperties()
    )


@dataclass(frozen=True)
class KubernetesIngressRouteToKubernetesTraefikServiceRelProperties(
    CartographyRelProperties
):
    lastupdated: PropertyRef = PropertyRef("lastupdated", set_in_kwargs=True)


@dataclass(frozen=True)
class KubernetesIngressRouteToKubernetesTraefikServiceRel(CartographyRelSchema):
    """Links an IngressRoute to a TraefikService its routes forward to."""

    target_node_label: str = "KubernetesTraefikService"
    target_node_matcher: TargetNodeMatcher = make_target_node_matcher(
        {
            "cluster_name": PropertyRef("CLUSTER_NAME", set_in_kwargs=True),
            "qualified_name": PropertyRef("backend_traefik_services", one_to_many=True),
        }
    )
    direction: LinkDirection = LinkDirection.OUTWARD
    rel_label: str = "TARGETS"
    properties: KubernetesIngressRouteToKubernetesTraefikServiceRelProperties = (
        KubernetesIngressRouteToKubernetesTraefikServiceRelProperties()
    )


@dataclass(frozen=True)
class KubernetesIngressRouteSchema(CartographyNodeSchema):
    "A Traefik IngressRoute that forwards traffic to Kubernetes services."

    label: str = "KubernetesIngressRoute"
    properties: KubernetesIngressRouteNodeProperties = (
        KubernetesIngressRouteNodeProperties()
    )
    sub_resource_relationship: KubernetesIngressRouteToKubernetesClusterRel = (
        KubernetesIngressRouteToKubernetesClusterRel()
    )
    other_relationships: OtherRelationships = OtherRelationships(
        [
            KubernetesIngressRouteToKubernetesNamespaceRel(),
            KubernetesIngressRouteToKubernetesServiceRel(),
            KubernetesIngressRouteToKubernetesTraefikServiceRel(),
        ]
    )
