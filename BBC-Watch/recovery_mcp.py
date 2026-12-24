"""Private stdio MCP relay. The parent owns the device and all action checks."""
import json
import socket
import sys


def dispatch(msg, port, token):
    method = msg["method"]
    if method == "initialize":
        return dict(protocolVersion=msg["params"]["protocolVersion"], capabilities={"tools": {}},
                    serverInfo=dict(name="bbc-watch", version="1"))
    if method == "tools/list":
        return {"tools": [dict(name="game", description="操作一次并返回最新截图和状态。observe 仅重新截图。坐标 1280×720。",
            inputSchema=dict(type="object", additionalProperties=False,
                properties=dict(action=dict(type="string", enum=["observe","tap","swipe","long_press","back",
                    "wait","restart_game","stop_bbc","dismiss_bbc","run_reenter","run_form","verify_form","resume_bbc"]),
                    quest_status=dict(type="string",enum=["unknown","visible","in_progress","ready_to_run","gone"]),
                    reason=dict(type="string"),
                    **{k:dict(type="integer") for k in ("x","y","x2","y2","duration_ms","seconds")}),
                required=["action","quest_status","reason"]))]}
    if method == "tools/call" and msg["params"]["name"] == "game":
        with socket.create_connection(("127.0.0.1", port), timeout=5) as conn:
            conn.settimeout(350)
            conn.sendall(json.dumps([token, msg["params"]["arguments"]]).encode()+b"\n")
            return json.loads(conn.makefile("rb").readline(12_000_000))
    if method in ("resources/list","resources/templates/list"):
        return {"resources" if method=="resources/list" else "resourceTemplates":[]}
    if method == "ping":
        return {}
    raise ValueError("Unsupported request")


if __name__ == "__main__":
    for line in sys.stdin.buffer:
        msg = json.loads(line)
        if "id" not in msg:
            continue
        response = dict(jsonrpc="2.0", id=msg["id"])
        try:
            response["result"] = dispatch(msg, int(sys.argv[1]), sys.argv[2])
        except Exception as exc:
            response["error"] = dict(code=-32603, message=str(exc)[:200])
        print(json.dumps(response), flush=True)
