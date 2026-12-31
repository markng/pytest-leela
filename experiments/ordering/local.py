"""Loopback-only llama.cpp benchmark server with constrained JSON decoding."""

import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer

from llama_cpp import Llama, LlamaGrammar

model = Llama(
    model_path=sys.argv[1],
    n_threads=2,
    n_threads_batch=2,
    n_ctx=4096,
    verbose=False,
    seed=7,
)


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        items = json.loads(data["messages"][1]["content"])["mutants"]
        parts = []
        for key, *_ in items:
            prefix = json.dumps({"id": key, "score": 0})[:-2]
            parts.append(json.dumps(prefix) + ' score "}"')
        grammar = (
            'root ::= "[" ' + ' "," '.join(parts) + ' "]"\nscore ::= "0." [0-9] | "1.0"'
        )
        result = model.create_chat_completion(
            messages=data["messages"],
            temperature=0,
            max_tokens=512,
            grammar=LlamaGrammar.from_string(grammar, verbose=False),
        )
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(result).encode())


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8819), Handler).serve_forever()
