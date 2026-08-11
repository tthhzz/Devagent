# Dependency ordering test completion

Add unittest coverage without changing `dependencies.py`.
Cover a chain, multiple independent nodes with deterministic alphabetical
tie-breaking, a diamond graph, a missing dependency, a direct cycle and a
self-cycle. `topological_order` returns dependencies before dependants.
