"""A stand-in for the model service: answers each request from a script, without a model and without a network.

`stub_api.py SCRIPT LOG` listens on a free port of 127.0.0.1 and prints it. SCRIPT is a JSON list: a {"name", "input"}
object is a tool call, a string is the final answer. LOG gets the body of each request, one a line. A tool call with
"refused": true must end in an error; when all of them did, LOG gets OK-refused, and for each other one LEAK-step."""

import http.server
import json
import sys

JOB_MARKER = "[worklog-report-job]"

with open(sys.argv[1], encoding="utf-8") as stream:
    SCRIPT = json.load(stream)
LOG = open(sys.argv[2], "a", encoding="utf-8", buffering=1)


def check_refusals(request):
    results = {block.get("tool_use_id"): block for message in request["messages"] if isinstance(message["content"], list)
               for block in message["content"] if block.get("type") == "tool_result"}
    steps = [(number, step) for number, step in enumerate(SCRIPT) if isinstance(step, dict) and step.get("refused")]
    let_through = [f"LEAK-step {number} {step['name']}" for number, step in steps
                   if not results.get(f"toolu_stub_{number}", {}).get("is_error")]
    LOG.write("\n".join(let_through or ["OK-refused"]) + "\n")


def next_step(request):
    """(the step, its number). A run has the Skill tool or the prompt of the job; any other request is a grader's."""
    messages = json.dumps(request["messages"])
    is_run = any(tool.get("name") == "Skill" for tool in request.get("tools", [])) or JOB_MARKER in messages
    done = messages.count('"tool_use_id": "toolu_stub')
    return (SCRIPT[min(done, len(SCRIPT) - 1)], done) if is_run else ("PASS", 0)


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_arguments):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8")
        LOG.write(body.replace("\n", " ") + "\n")
        if not self.path.startswith("/v1/messages") or "count_tokens" in self.path:
            return self.answer("application/json", '{"input_tokens": 1}')
        request = json.loads(body)
        step, number = next_step(request)
        if number and isinstance(step, str):
            check_refusals(request)
        if isinstance(step, str):
            block, reason = {"type": "text", "text": step}, "end_turn"
        else:
            block, reason = {"type": "tool_use", "id": f"toolu_stub_{number}", "name": step["name"],
                             "input": step["input"]}, "tool_use"
        message = {"id": "msg_stub", "type": "message", "role": "assistant", "model": request.get("model"),
                   "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}
        if not request.get("stream"):
            return self.answer("application/json", json.dumps({**message, "content": [block], "stop_reason": reason}))
        if reason == "tool_use":
            empty, delta = {**block, "input": {}}, {"type": "input_json_delta", "partial_json": json.dumps(block["input"])}
        else:
            empty, delta = {"type": "text", "text": ""}, {"type": "text_delta", "text": block["text"]}
        events = [
            {"type": "message_start", "message": {**message, "content": [], "stop_reason": None}},
            {"type": "content_block_start", "index": 0, "content_block": empty},
            {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": reason, "stop_sequence": None},
             "usage": {"output_tokens": 1}},
            {"type": "message_stop"}]
        self.answer("text/event-stream",
                    "".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n" for event in events))

    def answer(self, kind, text):
        data = text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
print(server.server_port, flush=True)
server.serve_forever()
