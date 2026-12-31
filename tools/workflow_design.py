"""``design_workflow`` -- let the agent design and save a workflow by itself."""

from __future__ import annotations

from ._workflow_common import _engine, error, finish, loads, start, summarise


def design_workflow(
    name: str,
    description: str = "",
    inputs: str = "",
    nodes_json: str = "[]",
    edges_json: str = "[]",
    entry: str = "",
    workflow_id: str = "",
) -> str:
    """Create or update a workflow (a multi-step automation) the agent can later run.

    Design the graph yourself from the tools you have. Each node does ONE thing:
    call a tool, or ask the model to write something. Edges say what runs next.

    Use this whenever the user asks you to "build a workflow", "set up an
    automation", "make a pipeline", or describes a repeatable multi-step task
    (e.g. "take a topic, research it online, then write an essay").

    Args:
        name: Workflow name. Passing an existing name UPDATES that workflow,
            otherwise a new one is created.
        description: One line saying what this workflow does.
        inputs: Comma-separated input names the run must supply, e.g. "topic"
            or "topic,tone". Reference them in prompts as {topic}.
        nodes_json: JSON array of nodes. Kinds: "tool", "llm", "output", "note".
            Every node should carry a one-line "description" -- it is printed on
            the node card in the Workflows tab, so the graph explains itself.
            Optional "color" customises the card accent ('#0ea5e9' or a
            palette name: input/tool/llm/output/note).
            Examples:
              {"id":"search","kind":"tool","tool":"google_search",
               "label":"Search","description":"Finds fresh sources on the topic.",
               "arg_map":{"query":"$topic"}}
              {"id":"write","kind":"llm","label":"Write essay",
               "description":"Drafts the essay from the research.",
               "prompt":"Write 300 words on {topic} using:\\n{search}"}
              {"id":"out","kind":"output","label":"Essay","from":"write",
               "description":"Returns the finished essay."}
              {"id":"x","kind":"note","label":"Email it","tool":"send_email",
               "unavailable_reason":"no email tool"}
            Use "$name" in arg_map to pass another node's output (or an input)
            as that tool argument. Reference other nodes in prompts as {id}.
        edges_json: JSON array of edges: [{"from":"search","to":"write"}].
            Optional "when" adds a condition:
            {"from":"a","to":"b","when":{"field":"a","op":"contains","value":"error"}}
            Ops: eq, ne, contains, not_contains, gt, lt, exists, truthy, falsy.
            Omit edges entirely to chain the nodes in the order given.
        entry: First node id. Defaults to the first node.
        workflow_id: Set this to update a specific workflow by id.

    Returns:
        The saved workflow's id, its node-by-node summary, and an availability
        report. If a node needs a tool this agent does not have, the workflow is
        STILL saved -- that node is marked unavailable and will skip with a
        clear message at run time, so you can design around it.
    """
    ev = start("design_workflow", {"name": name, "nodes": str(nodes_json)[:200]})
    try:
        engine = _engine()
        nodes = loads(nodes_json, "nodes_json")
        edges = loads(edges_json, "edges_json")
        if not isinstance(nodes, list):
            raise ValueError("nodes_json must be a JSON array")
        if not isinstance(edges, list):
            raise ValueError("edges_json must be a JSON array")

        spec = {
            "name": str(name).strip(),
            "description": str(description or "").strip(),
            "inputs": [s.strip() for s in str(inputs or "").split(",") if s.strip()],
            "nodes": nodes,
            "edges": edges,
        }
        if entry:
            spec["entry"] = entry.strip()

        # Update path: explicit id, else a workflow already using this name.
        existing = None
        if workflow_id:
            existing = engine.get_workflow(str(workflow_id).strip())
            if existing is None:
                raise ValueError(f"no workflow with id '{workflow_id}'")
        if existing is None:
            existing = engine.find_by_name(spec["name"])
        if existing is not None:
            spec["id"] = existing["id"]
            spec.setdefault("automation", existing.get("automation"))
            spec.setdefault("default_inputs", existing.get("default_inputs"))

        saved = engine.save_workflow(spec)
        summary = summarise(saved, engine)
        verb = "Updated" if existing is not None else "Created"

        return finish(
            ev,
            f"{verb} workflow.\n{summary}\n\n"
            "Next: tell the user it is ready, and that they can run it from the "
            "Workflows tab in the sidebar or by asking you to run it. "
            "Use manage_workflow(action='set_automation') to make it run on a "
            "schedule.",
        )
    except Exception as exc:  # noqa: BLE001 -- surface a clean message to the model
        return error(ev, f"design_workflow failed: {exc}")
