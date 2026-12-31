"""Workflow & automation engine.

``spec``     schema, validation, availability, Mermaid export
``canvas``   our own n8n-style node-card renderer (the Workflows page uses this)
``store``    JSON persistence under ``./workflow_defs``
``runner``   compiles a spec into a langgraph ``StateGraph`` and executes it
``scheduler`` background thread that fires enabled automations
``sync``     run an async workflow from Streamlit's synchronous thread
"""

from .runner import WorkflowError, compile_workflow, run_workflow_async, run_workflow_sync
from .scheduler import start as start_scheduler
from .scheduler import status as scheduler_status
from .scheduler import sync_jobs as scheduler_sync
from .canvas import build_statuses, canvas_height, canvas_html, layout
from .spec import (
    annotate_availability,
    known_tool_names,
    to_mermaid,
    validate_spec,
)
from .store import (
    delete_workflow,
    find_by_name,
    get_workflow,
    list_workflows,
    record_run,
    save_workflow,
    set_automation,
)

__all__ = [
    "WorkflowError",
    "annotate_availability",
    "build_statuses",
    "canvas_height",
    "canvas_html",
    "compile_workflow",
    "delete_workflow",
    "find_by_name",
    "get_workflow",
    "known_tool_names",
    "layout",
    "list_workflows",
    "record_run",
    "run_workflow_async",
    "run_workflow_sync",
    "save_workflow",
    "scheduler_status",
    "scheduler_sync",
    "set_automation",
    "start_scheduler",
    "to_mermaid",
    "validate_spec",
]
