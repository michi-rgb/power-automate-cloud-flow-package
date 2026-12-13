"""Summarize and check the recognized parts of a legacy flow package."""

import json
from graphlib import CycleError, TopologicalSorter


def object_at(value, path, errors):
    if isinstance(value, dict):
        return value
    errors.append(f"{path}: expected a JSON object.")
    return {}


def read_object(archive, name, errors):
    try:
        return object_at(json.loads(archive.read(name)), name, errors)
    except KeyError:
        errors.append(f"{name}: missing ZIP entry.")
        return {}
    except (ValueError, RecursionError):
        errors.append(f"{name}: invalid JSON.")
        return {}


def connector_name(identifier):
    return identifier.rsplit("/", 1)[-1] if isinstance(identifier, str) else None


def summarize_steps(steps, path, aliases, connectors, errors, *, actions=False):
    steps = object_at(steps, path, errors)
    report = []
    graph = TopologicalSorter()
    for name, value in steps.items():
        location = f"{path}/{name}"
        step = object_at(value, location, errors)
        step_type = step.get("type")
        summary = {"name": name, "type": step_type if isinstance(step_type, str) else None}
        inputs = step.get("inputs")
        host = inputs.get("host") if isinstance(inputs, dict) else None
        if isinstance(host, dict):
            alias = host.get("connectionReferenceName") or host.get("connectionName")
            connection = host.get("connection")
            if not alias and isinstance(connection, dict):
                alias = connection.get("referenceName")
            api = connector_name(host.get("apiId"))
            if isinstance(alias, str):
                summary["connection_reference"] = alias
                if aliases is not None:
                    if alias not in aliases:
                        errors.append(f"{location}: unknown connection reference {alias!r}.")
                    elif api and aliases[alias] and api != aliases[alias]:
                        errors.append(f"{location}: connector differs from connection reference {alias!r}.")
                    api = api or aliases.get(alias)
            if api:
                summary["connector"] = api
                connectors.add(api)
            if isinstance(host.get("operationId"), str):
                summary["operation_id"] = host["operationId"]
        if actions:
            dependencies = object_at(step.get("runAfter", {}), f"{location}/runAfter", errors)
            for dependency in sorted(dependencies.keys() - steps.keys()):
                errors.append(f"{location}/runAfter: {dependency!r} is outside this action scope.")
            graph.add(name, *(dependency for dependency in dependencies if dependency in steps))
            scopes = {}
            if "actions" in step:
                scopes["actions"] = step["actions"]
            for branch in ("else", "default"):
                if branch in step:
                    container = object_at(step[branch], f"{location}/{branch}", errors)
                    scopes[f"{branch}/actions"] = container.get("actions", {})
            for case, branch in object_at(step.get("cases", {}), f"{location}/cases", errors).items():
                container = object_at(branch, f"{location}/cases/{case}", errors)
                scopes[f"cases/{case}/actions"] = container.get("actions", {})
            for scope, body in scopes.items():
                summary[scope] = summarize_steps(body, f"{location}/{scope}", aliases, connectors, errors, actions=True)
        report.append(summary)
    if actions:
        try:
            graph.prepare()
        except CycleError as error:
            errors.append(f"{path}: runAfter cycle: {' -> '.join(error.args[1])}.")
    return report


def manifest_dependencies(resources, errors):
    dependencies = {}
    for key, value in resources.items():
        path = f"manifest.json/resources/{key}"
        resource = object_at(value, path, errors)
        targets = resource.get("dependsOn", [])
        if not isinstance(targets, list) or any(not isinstance(target, str) for target in targets):
            errors.append(f"{path}/dependsOn: expected a list of resource IDs.")
            targets = []
        for target in targets:
            if target not in resources:
                errors.append(f"{path}/dependsOn: unknown resource {target!r}.")
        dependencies[key] = targets
    return dependencies


def reachable_resources(flow_key, dependencies):
    pending = list(dependencies.get(flow_key, []))
    reachable = set()
    while pending:
        target = pending.pop()
        if target not in reachable:
            reachable.add(target)
            pending.extend(dependencies.get(target, []))
    return reachable


def check_map(mapping, path, resource_type, resources, reachable, errors):
    for key, target in mapping.items():
        if not isinstance(target, str) or target not in resources:
            errors.append(f"{path}/{key}: unknown manifest resource.")
            continue
        resource = resources[target]
        actual_type = resource.get("type", resource_type) if isinstance(resource, dict) else None
        if not isinstance(actual_type, str) or actual_type.casefold() != resource_type:
            errors.append(f"{path}/{key}: manifest resource has the wrong type.")
        if target not in reachable:
            errors.append(f"{path}/{key}: manifest resource is outside the flow's dependencies.")


def summarize_flow(archive, name, entries, manifest, resources, dependencies, errors):
    folder = name.rsplit("/", 1)[0]
    flow_key = folder.rsplit("/", 1)[-1]
    raw = read_object(archive, name, errors)
    props = object_at(raw.get("properties", raw), f"{name}/properties", errors)
    wdl = object_at(props.get("definition", props), f"{name}/definition", errors)
    if not {"triggers", "actions"}.intersection(wdl):
        errors.append(f"{name}: no workflow triggers or actions found.")
    ref_owner = props
    ref_path = name
    if "connectionReferences" not in props and "connections.json" in entries:
        ref_path = "connections.json"
        ref_owner = read_object(archive, ref_path, errors)
    refs = object_at(ref_owner.get("connectionReferences", {}), f"{ref_path}/connectionReferences", errors)
    aliases = {}
    for alias, value in refs.items():
        path = f"{ref_path}/connectionReferences/{alias}"
        ref = object_at(value, path, errors)
        api = object_at(ref.get("api", {}), f"{path}/api", errors)
        aliases[alias] = connector_name(api.get("name") or api.get("id") or ref.get("id"))

    connectors = {api for api in aliases.values() if api}
    declared_aliases = aliases if "connectionReferences" in ref_owner else None
    triggers = summarize_steps(wdl.get("triggers", {}), f"{name}/triggers", declared_aliases, connectors, errors)
    actions = summarize_steps(wdl.get("actions", {}), f"{name}/actions", declared_aliases, connectors, errors, actions=True)
    resource = object_at(resources.get(flow_key, {}), f"manifest.json/resources/{flow_key}", errors)
    if "resources" in manifest and flow_key not in resources:
        errors.append(f"{name}: flow folder has no matching manifest resource.")
    reachable = reachable_resources(flow_key, dependencies)
    maps = {}
    for filename, resource_type in (
        ("apisMap.json", "microsoft.powerapps/apis"),
        ("connectionsMap.json", "microsoft.powerapps/apis/connections"),
    ):
        path = f"{folder}/{filename}"
        if path in entries:
            mapping = read_object(archive, path, errors)
            maps[filename] = mapping
            check_map(mapping, path, resource_type, resources, reachable, errors)
            for api in sorted(connectors - mapping.keys()):
                if not any(alias in mapping for alias, connector in aliases.items() if connector == api):
                    errors.append(f"{path}: no mapping for connector {api!r}.")
    api_map = maps.get("apisMap.json", {})
    connection_map = maps.get("connectionsMap.json", {})
    for key, target in api_map.items():
        api = aliases.get(key) or key
        api_resource = resources.get(target) if isinstance(target, str) else None
        if api in connectors and isinstance(api_resource, dict):
            mapped_api = connector_name(api_resource.get("name") or api_resource.get("id"))
            if mapped_api and mapped_api != api:
                errors.append(f"{folder}/apisMap.json/{key}: mapped resource names another connector.")
    for key, target in connection_map.items():
        api_target = api_map.get(key, api_map.get(aliases.get(key)))
        if isinstance(target, str) and isinstance(api_target, str) and target in resources:
            if api_target not in reachable_resources(target, dependencies):
                errors.append(f"{folder}/connectionsMap.json/{key}: connection does not depend on its mapped API.")

    details = object_at(resource.get("details", {}), f"manifest.json/resources/{flow_key}/details", errors)
    package_details = object_at(manifest.get("details", {}), "manifest.json/details", errors)
    metadata_path = f"{folder}/flow.json"
    metadata = read_object(archive, metadata_path, errors) if metadata_path in entries else {}
    return {
        "definition": name,
        "display_name": next((value for value in (
            props.get("displayName"), metadata.get("displayName"),
            details.get("displayName"), package_details.get("displayName"),
        ) if isinstance(value, str) and value), None),
        "triggers": triggers,
        "actions": actions,
        "connectors": sorted(connectors),
        "connection_references": aliases,
    }


def inspect_legacy(archive, entries):
    errors = []
    manifest = read_object(archive, "manifest.json", errors)
    resources = object_at(manifest.get("resources", {}), "manifest.json/resources", errors)
    dependencies = manifest_dependencies(resources, errors)
    prefix = "Microsoft.Flow/flows/"
    definitions = sorted(name for name in entries if name.startswith(prefix) and name.endswith("/definition.json") and len(name.split("/")) == 4)
    if not definitions:
        errors.append("No flow definition under Microsoft.Flow/flows/<ID>/definition.json.")
    index_path = f"{prefix}manifest.json"
    if index_path in entries:
        index = read_object(archive, index_path, errors)
        assets = object_at(index.get("flowAssets"), f"{index_path}/flowAssets", errors)
        paths = assets.get("assetPaths")
        if not isinstance(paths, list) or any(not isinstance(path, str) for path in paths):
            errors.append(f"{index_path}: expected a list of flow folder IDs in assetPaths.")
        elif sorted(paths) != sorted(name.split("/")[2] for name in definitions):
            errors.append(f"{index_path}: assetPaths and flow definition folders differ.")
    flows = [summarize_flow(archive, name, entries, manifest, resources, dependencies, errors) for name in definitions]
    return flows, errors
