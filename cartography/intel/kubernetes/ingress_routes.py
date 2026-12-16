import logging
import re
from collections.abc import Callable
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
from cartography.models.kubernetes.ingress_routes import KubernetesIngressRouteSchema
from cartography.util import timeit

logger = logging.getLogger(__name__)

# Traefik v2.10+ and v3 serve traefik.io/v1alpha1, older installs serve
# traefik.containo.us/v1alpha1. Only one of the two is installed on a cluster.
INGRESS_ROUTE_API_VERSIONS = (
    ("traefik.io", "v1alpha1"),
    ("traefik.containo.us", "v1alpha1"),
)
INGRESS_ROUTES_PLURAL = "ingressroutes"

# A route match is expanded to disjunctive normal form so that each stored clause
# is an AND of host and path conditions. Cap the expansion: pathological rules with
# many ORs fall back to a single clause carrying the raw match as unmodeled.
MAX_ROUTE_CLAUSES = 32

_HOST_MATCHERS = {"host": "exact", "hostregexp": "regexp"}
_PATH_MATCHERS = {"path": "exact", "pathprefix": "prefix", "pathregexp": "regexp"}
# Traefik v2 HostRegexp supports named placeholders: HostRegexp(`{sub:[a-z]+}.example.com`)
_LEGACY_HOST_REGEXP = re.compile(r"\{([A-Za-z0-9_]+):([^{}]*)\}")
# Best-effort host/path scan used when a match expression cannot be parsed.
_FALLBACK_MATCHER = re.compile(
    r"(Host|HostRegexp|Path|PathPrefix|PathRegexp)\(\s*[`\"']([^`\"']*)[`\"']\s*\)",
    re.IGNORECASE,
)


class _MatchParseError(ValueError):
    pass


class _Condition:
    __slots__ = ("dimension", "kind", "value", "source")

    def __init__(self, dimension: str, kind: str, value: str, source: str) -> None:
        self.dimension = dimension  # 'host' | 'path' | 'unmodeled'
        self.kind = kind  # 'exact' | 'prefix' | 'regexp' | 'raw'
        self.value = value
        self.source = source


def _read_call_args(text: str, open_idx: int) -> tuple[list[str], int]:
    """Read the argument list of a matcher call starting at `text[open_idx] == '('`."""
    args: list[str] = []
    i = open_idx + 1
    while i < len(text):
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        if ch == ")":
            return args, i + 1
        if ch == ",":
            i += 1
            continue
        if ch in "`\"'":
            quote = ch
            end = text.find(quote, i + 1)
            if end == -1:
                raise _MatchParseError(
                    f"unterminated string in match expression: {text}"
                )
            args.append(text[i + 1 : end])
            i = end + 1
            continue
        raise _MatchParseError(f"unexpected argument in match expression: {text}")
    raise _MatchParseError(f"unclosed matcher call in match expression: {text}")


def _tokenize_match(match: str) -> list[tuple[str, Any]]:
    tokens: list[tuple[str, Any]] = []
    i = 0
    n = len(match)
    while i < n:
        ch = match[i]
        if ch.isspace():
            i += 1
            continue
        if match.startswith("&&", i):
            tokens.append(("and", None))
            i += 2
            continue
        if match.startswith("||", i):
            tokens.append(("or", None))
            i += 2
            continue
        if ch == "(":
            tokens.append(("lparen", None))
            i += 1
            continue
        if ch == ")":
            tokens.append(("rparen", None))
            i += 1
            continue
        word = re.match(r"[A-Za-z_][A-Za-z0-9_]*", match[i:])
        if not word:
            raise _MatchParseError(f"unexpected character in match expression: {match}")
        name = word.group(0)
        j = i + len(name)
        while j < n and match[j].isspace():
            j += 1
        if j >= n or match[j] != "(":
            raise _MatchParseError(
                f"expected '(' after {name} in match expression: {match}"
            )
        args, end = _read_call_args(match, j)
        tokens.append(("call", (name, args, match[i:end])))
        i = end
    return tokens


def _condition(name: str, arg: str, source: str) -> _Condition:
    key = name.lower()
    if key in _HOST_MATCHERS:
        return _Condition("host", _HOST_MATCHERS[key], arg, source)
    if key in _PATH_MATCHERS:
        return _Condition("path", _PATH_MATCHERS[key], arg, source)
    return _Condition("unmodeled", "raw", "", source)


def _parse_primary(
    tokens: list[tuple[str, Any]], pos: int
) -> tuple[list[list[_Condition]], int]:
    if pos >= len(tokens):
        raise _MatchParseError("unexpected end of match expression")
    kind, value = tokens[pos]
    if kind == "lparen":
        clauses, pos = _parse_expression(tokens, pos + 1)
        if pos >= len(tokens) or tokens[pos][0] != "rparen":
            raise _MatchParseError("unclosed group in match expression")
        return clauses, pos + 1
    if kind == "call":
        name, args, source = value
        # A matcher with several arguments is an OR of those arguments: all of
        # them belong to one clause and the per-dimension regex ORs them.
        clause = []
        for arg in args or []:
            condition = _condition(name, arg, source)
            if condition.dimension != "unmodeled" and not condition.value.strip():
                continue
            clause.append(condition)
        if not clause:
            clause = [_Condition("unmodeled", "raw", "", source)]
        return [clause], pos + 1
    raise _MatchParseError(f"unexpected token in match expression: {kind}")


def _parse_and(
    tokens: list[tuple[str, Any]], pos: int
) -> tuple[list[list[_Condition]], int]:
    left, pos = _parse_primary(tokens, pos)
    while pos < len(tokens) and tokens[pos][0] == "and":
        right, pos = _parse_primary(tokens, pos + 1)
        if len(left) * len(right) > MAX_ROUTE_CLAUSES:
            raise _MatchParseError("match expression expands to too many clauses")
        left = [a + b for a in left for b in right]
    return left, pos


def _parse_expression(
    tokens: list[tuple[str, Any]], pos: int
) -> tuple[list[list[_Condition]], int]:
    clauses, pos = _parse_and(tokens, pos)
    while pos < len(tokens) and tokens[pos][0] == "or":
        right, pos = _parse_and(tokens, pos + 1)
        clauses = clauses + right
    return clauses, pos


def _fallback_clauses(match: str) -> list[list[_Condition]]:
    """Best-effort clauses for a match expression the parser does not understand."""
    conditions = []
    for name, value in _FALLBACK_MATCHER.findall(match):
        key = name.lower()
        if key in _HOST_MATCHERS:
            conditions.append(_Condition("host", _HOST_MATCHERS[key], value, match))
        elif key in _PATH_MATCHERS:
            conditions.append(_Condition("path", _PATH_MATCHERS[key], value, match))
    conditions.append(_Condition("unmodeled", "raw", "", match))
    return [conditions]


def _parse_match(match: str) -> list[list[_Condition]]:
    """Expand a Traefik `match` expression into clauses of ANDed conditions.

    Each clause is a list of conditions; the conditions of one clause are ANDed
    and conditions of the same dimension within a clause are ORed.
    """
    if not match.strip():
        return [[]]
    try:
        tokens = _tokenize_match(match)
        clauses, pos = _parse_expression(tokens, 0)
        if pos != len(tokens):
            raise _MatchParseError("trailing tokens in match expression")
        if len(clauses) > MAX_ROUTE_CLAUSES:
            raise _MatchParseError("match expression expands to too many clauses")
        return clauses
    except (_MatchParseError, RecursionError):
        return _fallback_clauses(match)


def _search_regex(pattern: str) -> str:
    """Traefik regexp matchers are unanchored searches; restore that for full-match `=~`."""
    return f".*(?:{pattern}).*"


def _host_fragment(condition: _Condition) -> str:
    value = condition.value.strip().lower()
    if condition.kind == "exact":
        if value.startswith("*."):
            return r"[^.]+\." + re.escape(value[2:])
        return re.escape(value)
    pattern = _LEGACY_HOST_REGEXP.sub(lambda m: f"(?:{m.group(2)})", condition.value)
    return _search_regex(pattern)


def _path_fragment(condition: _Condition) -> str:
    if condition.kind == "exact":
        return re.escape(condition.value)
    if condition.kind == "prefix":
        return re.escape(condition.value) + ".*"
    return _search_regex(condition.value)


def _dimension_regex(
    conditions: list[_Condition], fragment: Callable[[_Condition], str]
) -> str:
    if not conditions:
        return ""
    try:
        expr = "^(?:" + "|".join(fragment(c) for c in conditions) + ")$"
        re.compile(expr)
    except re.error:
        raise _MatchParseError(
            f"unsupported regexp in route match: {conditions[0].source}"
        )
    return expr


def _host_display(condition: _Condition) -> str:
    if condition.kind == "exact":
        return condition.value.strip().lower()
    return "re:" + condition.value


def _path_display(condition: _Condition) -> str:
    value = condition.value
    if condition.kind == "exact":
        return value
    if condition.kind == "prefix":
        if value in ("", "/"):
            return "/*"
        return value.rstrip("/") + "/*"
    return "re:" + value


def _route_services(
    spec_route: dict[str, Any], namespace: str
) -> tuple[list[str], list[str], list[str]]:
    """Return (Service backends, TraefikService backends, unmodeled notes) for one Traefik route."""
    backends: list[str] = []
    traefik_services: list[str] = []
    notes: list[str] = []
    for service in spec_route.get("services") or []:
        kind = service.get("kind") or "Service"
        name = service.get("name")
        if not name:
            continue
        service_namespace = service.get("namespace") or namespace
        ref = get_qualified_resource_name(service_namespace, name)
        port = service.get("port")
        if port is not None and str(port) != "":
            ref = f"{ref}:{port}"
        if kind == "Service":
            backends.append(ref)
        elif kind == "TraefikService":
            traefik_services.append(ref)
        else:
            notes.append(f"{kind}({name})")
    return backends, traefik_services, notes


def _render_clauses(
    clauses: list[list[_Condition]], match: str, backend_notes: list[str]
) -> list[tuple[str, str, str, str, str, list[_Condition]]]:
    rendered = []
    for clause in clauses:
        host_conds = [c for c in clause if c.dimension == "host"]
        path_conds = [c for c in clause if c.dimension == "path"]
        unmodeled = [c for c in clause if c.dimension == "unmodeled"]
        notes = [c.source for c in unmodeled] + list(backend_notes)
        host_regex = ""
        if host_conds:
            try:
                host_regex = _dimension_regex(host_conds, _host_fragment)
            except _MatchParseError:
                notes.extend(c.source for c in host_conds)
        path_regex = ""
        if path_conds:
            try:
                path_regex = _dimension_regex(path_conds, _path_fragment)
            except _MatchParseError:
                notes.extend(c.source for c in path_conds)
        rendered.append(
            (
                "|".join(_host_display(c) for c in host_conds),
                "|".join(_path_display(c) for c in path_conds),
                host_regex,
                path_regex,
                "|".join(notes),
                host_conds,
            )
        )
    return rendered


def transform_ingress_routes(
    ingress_routes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    transformed: list[dict[str, Any]] = []
    for ingress_route in ingress_routes:
        metadata = ingress_route.get("metadata", {})
        spec = ingress_route.get("spec", {}) or {}
        namespace = metadata["namespace"]
        name = metadata["name"]
        entry_points = [str(ep) for ep in spec.get("entryPoints") or []]

        route_matches: list[str] = []
        route_hosts: list[str] = []
        route_paths: list[str] = []
        route_host_regexes: list[str] = []
        route_path_regexes: list[str] = []
        route_backends: list[str] = []
        route_traefik_services: list[str] = []
        route_priorities: list[str] = []
        route_unmodeled: list[str] = []
        host_names: set[str] = set()
        backend_services: set[str] = set()
        backend_traefik_services: set[str] = set()

        for spec_route in spec.get("routes") or []:
            match = spec_route.get("match") or ""
            priority = spec_route.get("priority")
            priority_str = "" if priority is None else str(priority)
            backends, traefik_services, backend_notes = _route_services(
                spec_route, namespace
            )
            for backend in backends:
                backend_services.add(
                    backend.rsplit(":", 1)[0] if ":" in backend else backend
                )
            for traefik_service in traefik_services:
                backend_traefik_services.add(
                    traefik_service.rsplit(":", 1)[0]
                    if ":" in traefik_service
                    else traefik_service
                )

            clauses = _parse_match(match)
            rendered = _render_clauses(clauses, match, backend_notes)

            for (
                display_hosts,
                display_paths,
                host_regex,
                path_regex,
                unmodeled_note,
                host_conds,
            ) in rendered:
                route_matches.append(match)
                route_hosts.append(display_hosts)
                route_paths.append(display_paths)
                route_host_regexes.append(host_regex)
                route_path_regexes.append(path_regex)
                route_backends.append("|".join(backends))
                route_traefik_services.append("|".join(traefik_services))
                route_priorities.append(priority_str)
                route_unmodeled.append(unmodeled_note)
                for cond in host_conds:
                    if cond.kind == "exact" and cond.value.strip():
                        host_names.add(cond.value.strip().lower())

        transformed.append(
            {
                "uid": metadata["uid"],
                "name": name,
                "namespace": namespace,
                "qualified_name": get_qualified_resource_name(namespace, name),
                "entry_points": entry_points,
                "host_names": sorted(host_names),
                "route_matches": route_matches,
                "route_hosts": route_hosts,
                "route_paths": route_paths,
                "route_host_regexes": route_host_regexes,
                "route_path_regexes": route_path_regexes,
                "route_backends": route_backends,
                "route_traefik_services": route_traefik_services,
                "route_priorities": route_priorities,
                "route_unmodeled": route_unmodeled,
                "backend_service_qualified_names": sorted(backend_services),
                "backend_traefik_services": sorted(backend_traefik_services),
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
def get_ingress_routes(client: K8sClient) -> list[dict[str, Any]]:
    for group, version in INGRESS_ROUTE_API_VERSIONS:
        ingress_routes = list_cluster_custom_objects(
            client,
            group=group,
            version=version,
            plural=INGRESS_ROUTES_PLURAL,
        )
        if ingress_routes:
            return ingress_routes
    return []


@timeit
def load_ingress_routes(
    neo4j_session: neo4j.Session,
    ingress_routes: list[dict[str, Any]],
    update_tag: int,
    cluster_id: str,
    cluster_name: str,
) -> None:
    load(
        neo4j_session,
        KubernetesIngressRouteSchema(),
        ingress_routes,
        lastupdated=update_tag,
        CLUSTER_ID=cluster_id,
        CLUSTER_NAME=cluster_name,
    )


@timeit
def cleanup(session: neo4j.Session, common_job_parameters: dict[str, Any]) -> None:
    GraphJob.from_node_schema(
        KubernetesIngressRouteSchema(), common_job_parameters
    ).run(session)


@timeit
def sync_ingress_routes(
    neo4j_session: neo4j.Session,
    client: K8sClient,
    update_tag: int,
    common_job_parameters: dict[str, Any],
) -> None:
    try:
        raw_ingress_routes = get_ingress_routes(client)
    except ApiException as err:
        if err.status in (401, 403):
            # Skipping load + cleanup is intentional: if the operator previously
            # granted these verbs and later revoked them, running cleanup would
            # wipe the existing KubernetesIngressRoute subgraph for this cluster.
            logger.warning(
                "Cartography lacks permission to list Traefik IngressRoutes on "
                "cluster %s (status %s). Skipping IngressRoute sync and preserving "
                "previously synced data. Grant `list ingressroutes` in the "
                "traefik.io group to enable ingestion.",
                client.name,
                err.status,
            )
            return
        raise

    ingress_routes = transform_ingress_routes(raw_ingress_routes)
    load_ingress_routes(
        neo4j_session,
        ingress_routes,
        update_tag=update_tag,
        cluster_id=common_job_parameters["CLUSTER_ID"],
        cluster_name=client.name,
    )
    cleanup(neo4j_session, common_job_parameters)
