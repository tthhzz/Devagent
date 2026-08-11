import heapq


def topological_order(graph: dict[str, list[str]]) -> list[str]:
    nodes = set(graph)
    for node, deps in graph.items():
        missing = set(deps) - nodes
        if missing:
            raise KeyError(f"missing dependencies for {node}: {sorted(missing)}")
    indegree = {node: len(set(deps)) for node, deps in graph.items()}
    children = {node: [] for node in graph}
    for node, deps in graph.items():
        for dep in set(deps):
            children[dep].append(node)
    ready = [node for node, degree in indegree.items() if degree == 0]
    heapq.heapify(ready)
    result = []
    while ready:
        node = heapq.heappop(ready)
        result.append(node)
        for child in children[node]:
            indegree[child] -= 1
            if indegree[child] == 0:
                heapq.heappush(ready, child)
    if len(result) != len(graph):
        raise ValueError("dependency cycle")
    return result
