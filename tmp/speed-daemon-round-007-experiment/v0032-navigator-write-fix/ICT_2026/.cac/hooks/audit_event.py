from __future__ import annotations

from common import append_audit, read_event, role_name, tool_input


def main() -> int:
    event, error = read_event()
    if event is None:
        append_audit("post-tool", "UNPARSEABLE", {"reason": error})
        return 0
    data = tool_input(event)
    response = event.get("tool_response")
    exit_code = None
    if isinstance(response, dict):
        exit_code = response.get("exitCode", response.get("exit_code"))
    append_audit(
        "post-tool",
        "OBSERVED",
        {
            "tool_name": event.get("tool_name"),
            "agent_name": role_name(event),
            "file_path": data.get("file_path", data.get("path")),
            "command": data.get("command"),
            "exit_code": exit_code,
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

