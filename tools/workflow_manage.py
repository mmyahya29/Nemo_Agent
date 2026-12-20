"""``manage_workflow`` -- list, inspect, schedule and delete workflows."""

from __future__ import annotations

from ._workflow_common import _engine, error, finish, loads, start


def manage_workflow(
    action: str,
    workflow_id: str = "",
    automation_json: str = "",
    inputs_json: str = "",
) -> str:
    """Inspect and control saved workflows and their automations.

    Args:
        action: One of:
            "list"            -- every workflow with id, inputs, node count,
                                 availability and automation status.
            "get"             -- full detail for one workflow, including a
                                 Mermaid diagram and last run.
            "history"         -- the last runs of one workflow.
            "delete"          -- permanently remove one workflow.
            "set_automation"  -- turn scheduling on/off for one workflow.
            "clear_automation"-- disable the schedule (the workflow stays).
        workflow_id: Workflow id ("wf_...") or exact name. Required for every
            action except "list".
        automation_json: Only for "set_automation". JSON object, e.g.
            {"enabled": true, "kind": "interval", "every_minutes": 60}
            or {"enabled": true, "kind": "daily", "at": "09:00"}
            kind "interval" repeats every N minutes; kind "daily" fires once a
            day at "at" (local time, 24h "HH:MM").
        inputs_json: Only for "set_automation". The input values a scheduled
            run should use, e.g. {"topic": "renewable energy"}. Without this a
            scheduled run starts with empty inputs.

    Returns:
        Text describing the result. Automations run in the background and write
        their outcome back into the workflow, so "history" shows them.
    """
    ev = start("manage_workflow", {"action": action, "workflow_id": workflow_id})
    try:
        engine = _engine()
        act = str(action or "").strip().lower()
        wf_id = str(workflow_id or "").strip()

        def need() -> dict:
            wf = engine.get_workflow(wf_id) or engine.find_by_name(wf_id)
            if wf is None:
                raise ValueError(f"no workflow named '{wf_id}'")
            return wf

        if act == "list":
            items = engine.list_workflows()
            if not items:
                return finish(
                    ev,
                    "No workflows yet. Use design_workflow to create the first one.",
                )
            lines = [f"{len(items)} workflow(s):"]
            for wf in items:
                auto = wf.get("automation") or {}
                sched = (
                    "⏰ on"
                    if auto.get("enabled")
                    else "⏰ off"
                )
                detail = ""
                if auto.get("enabled"):
                    if auto.get("kind") == "daily":
                        detail = f" daily@{auto.get('at')}"
                    else:
                        detail = f" every {auto.get('every_minutes')}m"
                ann = engine.annotate_availability(wf)
                gap = "" if ann.get("complete") else " ⚠️ " + ", ".join(ann["missing"])
                last = wf.get("last_run") or {}
                last_s = (
                    f" | last: {'✅' if last.get('ok') else '❌'} {last.get('finished_at', '')}"
                    if last
                    else ""
                )
                lines.append(
                    f"- {wf.get('id')}  \"{wf.get('name')}\"  "
                    f"({len(wf.get('nodes') or [])} nodes, inputs: "
                    f"{', '.join(wf.get('inputs') or []) or 'none'})  {sched}{detail}{gap}{last_s}"
                )
            return finish(ev, "\n".join(lines))

        if act == "get":
            wf = need()
            ann = engine.annotate_availability(wf)
            lines = [
                f"id: {wf.get('id')}",
                f"name: {wf.get('name')}",
                f"description: {wf.get('description') or '(none)'}",
                f"inputs: {', '.join(wf.get('inputs') or []) or '(none)'}",
                f"entry: {wf.get('entry') or '(first node)'}",
                f"automation: {wf.get('automation')}",
                "",
                "Mermaid:",
                "```mermaid",
                engine.to_mermaid(wf),
                "```",
                "",
                "Nodes:",
            ]
            for n in ann["nodes"]:
                mark = "✅" if n.get("available", True) else "⚠️"
                extra = n.get("prompt") or n.get("tool") or ""
                lines.append(
                    f"  {mark} {n.get('id')} [{n.get('kind')}] {n.get('label') or ''} {extra}"
                )
            missing = ann.get("missing") or []
            if missing:
                lines.append("UNAVAILABLE: " + ", ".join(missing))
            return finish(ev, "\n".join(lines))

        if act == "history":
            wf = need()
            runs = wf.get("runs") or []
            if not runs:
                return finish(ev, "No runs recorded yet.")
            lines = [f"{len(runs)} run(s) for {wf.get('name')}:"]
            for r in runs[-10:]:
                mark = "✅" if r.get("ok") else "❌"
                src = r.get("source", "?")
                lines.append(
                    f"  {mark} {r.get('finished_at')}  {r.get('ms', 0)} ms  "
                    f"[{src}]  {str(r.get('error') or '')[:120]}"
                )
            return finish(ev, "\n".join(lines))

        if act == "delete":
            wf = need()
            engine.delete_workflow(str(wf["id"]))
            try:
                _engine().scheduler_sync()
            except Exception:  # noqa: BLE001
                pass
            return finish(ev, f"Deleted workflow {wf.get('id')} \"{wf.get('name')}\".")

        if act in ("set_automation", "clear_automation"):
            wf = need()
            if act == "clear_automation":
                updated = engine.set_automation(str(wf["id"]), False)
                engine.scheduler_sync()
                return finish(
                    ev,
                    f"Automation disabled for {wf.get('name')}. The workflow itself "
                    "is untouched and can still be run manually.",
                )

            cfg = loads(automation_json, "automation_json") or {}
            if not isinstance(cfg, dict):
                raise ValueError("automation_json must be a JSON object")
            defaults = None
            if inputs_json:
                defaults = loads(inputs_json, "inputs_json") or {}
                if not isinstance(defaults, dict):
                    raise ValueError("inputs_json must be a JSON object")
            kind = str(cfg.get("kind", "interval"))
            updated = engine.set_automation(
                str(wf["id"]),
                enabled=bool(cfg.get("enabled", True)),
                kind=kind,
                every_minutes=int(cfg.get("every_minutes", 60) or 60),
                at=str(cfg.get("at", "09:00") or "09:00"),
                default_inputs=defaults,
            )
            engine.scheduler_sync()
            auto = (updated or {}).get("automation") or {}
            when = (
                f"daily at {auto.get('at')}"
                if auto.get("kind") == "daily"
                else f"every {auto.get('every_minutes')} minutes"
            )
            return finish(
                ev,
                f"Automation {'ENABLED' if auto.get('enabled') else 'disabled'} for "
                f"{wf.get('name')}: {when}. It runs in the background; check "
                "manage_workflow(action='history') for results.",
            )

        return error(
            ev,
            f"unknown action '{action}'. Use list, get, history, delete, "
            "set_automation or clear_automation.",
        )
    except Exception as exc:  # noqa: BLE001
        return error(ev, f"manage_workflow failed: {exc}")
