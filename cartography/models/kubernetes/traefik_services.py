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
class KubernetesTraefikServiceNodeProperties(CartographyNodeProperties):
    id: PropertyRef = PropertyRef("uid", description="UID of the TraefikService.")
    name: PropertyRef = PropertyRef(
        "name", extra_index=True, description="Name of the TraefikService."
    )
    namespace: PropertyRef = PropertyRef(
        "namespace",
        extra_index=True,
        description="The Kubernetes namespace where this TraefikService is deployed.",
    )
    qualified_name: PropertyRef = PropertyRef(
        "qualified_name",
        extra_index=True,
        description="`<namespace>/<name>` identifier of the TraefikService.",
    )
    service_type: PropertyRef = PropertyRef(
        "service_type",
        description="TraefikService type: `weighted` or `mirroring`.",
    )
    backends: PropertyRef = PropertyRef(
        "backends",
        description="Backend references of the TraefikService as `<namespace>/<name>[:<port>]` with weight or percent, joined by '|'.",
    )
    unmodeled: PropertyRef = PropertyRef(
        "unmodeled",
        description="Backends of kinds other than Service and TraefikService.",
    )
    backend_service_qualified_names: PropertyRef = PropertyRef(
        "backend_service_qualified_names",
        description="`<namespace>/<name>` of the Kubernetes services the TraefikService forwards to, used to link the TraefikService to its `KubernetesService` backends.",
    )
    backend_traefik_services: PropertyRef = PropertyRef(
        "backend_traefik_services",
        description="`<namespace>/<name>` of nested TraefikServices the TraefikService forwards to, used to link the TraefikService to its `KubernetesTraefikService` backends.",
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
        description="Name of the Kubernetes cluster where this TraefikService is deployed.",
    )
    lastupdated: PropertyRef = PropertyRef("lastupdated", set_in_kwargs=True)


@dataclass(frozen=True)
class KubernetesTraefikServiceToKubernetesClusterRelProperties(
    CartographyRelProperties
):
    lastupdated: PropertyRef = PropertyRef("lastupdated", set_in_kwargs=True)


@dataclass(frozen=True)
class KubernetesTraefikServiceToKubernetesClusterRel(CartographyRelSchema):
    """Links a cluster to one of its TraefikServices."""

    target_node_label: str = "KubernetesCluster"
    target_node_matcher: TargetNodeMatcher = make_target_node_matcher(
        {"id": PropertyRef("CLUSTER_ID", set_in_kwargs=True)}
    )
    direction: LinkDirection = LinkDirection.INWARD
    rel_label: str = "RESOURCE"
    properties: KubernetesTraefikServiceToKubernetesClusterRelProperties = (
        KubernetesTraefikServiceToKubernetesClusterRelProperties()
    )


@dataclass(frozen=True)
class KubernetesTraefikServiceToKubernetesNamespaceRelProperties(
    CartographyRelProperties
):
    lastupdated: PropertyRef = PropertyRef("lastupdated", set_in_kwargs=True)


@dataclass(frozen=True)
class KubernetesTraefikServiceToKubernetesNamespaceRel(CartographyRelSchema):
    """Links a namespace to a TraefikService it contains."""

    target_node_label: str = "KubernetesNamespace"
    target_node_matcher: TargetNodeMatcher = make_target_node_matcher(
        {
            "cluster_name": PropertyRef("CLUSTER_NAME", set_in_kwargs=True),
            "name": PropertyRef("namespace"),
        }
    )
    direction: LinkDirection = LinkDirection.INWARD
    rel_label: str = "CONTAINS"
    properties: KubernetesTraefikServiceToKubernetesNamespaceRelProperties = (
        KubernetesTraefikServiceToKubernetesNamespaceRelProperties()
    )


@dataclass(frozen=True)
class KubernetesTraefikServiceToKubernetesServiceRelProperties(
    CartographyRelProperties
):
    lastupdated: PropertyRef = PropertyRef("lastupdated", set_in_kwargs=True)


@dataclass(frozen=True)
class KubernetesTraefikServiceToKubernetesServiceRel(CartographyRelSchema):
    """Links a TraefikService to a Kubernetes service it forwards to."""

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
    properties: KubernetesTraefikServiceToKubernetesServiceRelProperties = (
        KubernetesTraefikServiceToKubernetesServiceRelProperties()
    )


@dataclass(frozen=True)
class KubernetesTraefikServiceToTraefikServiceRelProperties(CartographyRelProperties):
    lastupdated: PropertyRef = PropertyRef("lastupdated", set_in_kwargs=True)


@dataclass(frozen=True)
class KubernetesTraefikServiceToTraefikServiceRel(CartographyRelSchema):
    """Links a TraefikService to a nested TraefikService it forwards to."""

    target_node_label: str = "KubernetesTraefikService"
    target_node_matcher: TargetNodeMatcher = make_target_node_matcher(
        {
            "cluster_name": PropertyRef("CLUSTER_NAME", set_in_kwargs=True),
            "qualified_name": PropertyRef("backend_traefik_services", one_to_many=True),
        }
    )
    direction: LinkDirection = LinkDirection.OUTWARD
    rel_label: str = "TARGETS"
    properties: KubernetesTraefikServiceToTraefikServiceRelProperties = (
        KubernetesTraefikServiceToTraefikServiceRelProperties()
    )


@dataclass(frozen=True)
class KubernetesTraefikServiceSchema(CartographyNodeSchema):
    """A Traefik TraefikService (weighted or mirroring) that forwards traffic to Services or other TraefikServices."""

    label: str = "KubernetesTraefikService"
    properties: KubernetesTraefikServiceNodeProperties = (
        KubernetesTraefikServiceNodeProperties()
    )
    sub_resource_relationship: KubernetesTraefikServiceToKubernetesClusterRel = (
        KubernetesTraefikServiceToKubernetesClusterRel()
    )
    other_relationships: OtherRelationships = OtherRelationships(
        [
            KubernetesTraefikServiceToKubernetesNamespaceRel(),
            KubernetesTraefikServiceToKubernetesServiceRel(),
            KubernetesTraefikServiceToTraefikServiceRel(),
        ]
    )
