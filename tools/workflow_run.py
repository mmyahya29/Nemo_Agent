"""``run_workflow`` -- execute a saved workflow and report what happened."""

from __future__ import annotations

from ._workflow_common import _engine, error, finish, format_run, loads, start


def run_workflow(workflow_id: str, inputs_json: str = "{}") -> str:
    """Run a saved workflow and return its trace plus final result.

    Args:
        workflow_id: The workflow's id (starts with "wf_") or its exact name.
        inputs_json: JSON object of input values for the declared inputs,
            e.g. {"topic": "Rust ownership"}. Omit or "{}" if it declares none.

    Returns:
        A step-by-step trace (each node, timing, availability skips) followed by
        the RESULT. Nodes whose tool is unavailable are skipped with a warning
        rather than failing the whole run.
    """
    ev = start("run_workflow", {"workflow_id": workflow_id})
    try:
        engine = _engine()
        wf = engine.get_workflow(str(workflow_id).strip())
        if wf is None:
            wf = engine.find_by_name(str(workflow_id).strip())
        if wf is None:
            raise ValueError(
                f"no workflow named '{workflow_id}'. "
                "Use manage_workflow(action='list') to see what exists."
            )

        inputs = loads(inputs_json, "inputs_json")
        if not isinstance(inputs, dict):
            raise ValueError("inputs_json must be a JSON object")

        declared = wf.get("inputs") or []
        missing = [k for k in declared if not str(inputs.get(k, "")).strip()]
        if missing:
            raise ValueError(
                "missing required input(s): " + ", ".join(missing)
                + f". This workflow expects: {', '.join(declared)}"
            )

        run = engine.run_workflow_sync(wf, inputs)
        run["source"] = "agent"
        engine.record_run(str(wf["id"]), run)
        return finish(ev, format_run(run))
    except Exception as exc:  # noqa: BLE001
        return error(ev, f"run_workflow failed: {exc}")
