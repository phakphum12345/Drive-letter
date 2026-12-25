import json, os, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OLLAMA = os.environ.get('OLLAMA_URL', 'http://127.0.0.1:11434')
TOKEN = os.environ.get('ADAPTER_TOKEN', '')
MODEL = os.environ.get('ADAPTER_MODEL', 'llama-16k:latest')
HOST = os.environ.get('ADAPTER_HOST', '127.0.0.1')
PORT = int(os.environ.get('ADAPTER_PORT', '8787'))

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        print(self.command, self.path, flush=True)
    def send_json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def auth_ok(self):
        return not TOKEN or self.headers.get('Authorization') == 'Bearer ' + TOKEN
    def do_GET(self):
        if not self.auth_ok():
            return self.send_json(401, {'error': 'bad token'})
        if self.path == '/health':
            try:
                with urllib.request.urlopen(OLLAMA + '/api/tags', timeout=5) as r:
                    r.read()
                return self.send_json(200, {'ok': True, 'model': MODEL, 'ollama': OLLAMA})
            except Exception as e:
                return self.send_json(502, {'ok': False, 'error': str(e)})
        if self.path == '/v1/models':
            return self.send_json(200, {'object': 'list', 'data': [{'id': MODEL, 'object': 'model', 'owned_by': 'local'}]})
        return self.send_json(404, {'error': 'not found'})
    def do_POST(self):
        if not self.auth_ok():
            return self.send_json(401, {'error': 'bad token'})
        if self.path != '/v1/chat/completions':
            return self.send_json(404, {'error': 'not found'})
        length = int(self.headers.get('Content-Length') or 0)
        try:
            data = json.loads(self.rfile.read(length) or b'{}')
        except Exception:
            return self.send_json(400, {'error': 'bad json'})
        data.setdefault('model', MODEL)
        data['stream'] = False
        req = urllib.request.Request(
            OLLAMA + '/v1/chat/completions',
            data=json.dumps(data).encode(),
            headers={'Content-Type': 'application/json'},
            method='POST')
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                obj = json.loads(r.read() or b'{}')
                obj.setdefault('usage', {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0})
                obj['resource_control'] = {'actual_cost': '0', 'currency': 'USD', 'local': True}
                payload = json.dumps(obj).encode()
                self.send_response(r.status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
        except urllib.error.HTTPError as e:
            payload = e.read()
            self.send_response(e.code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except Exception as e:
            return self.send_json(502, {'error': str(e)})

if __name__ == '__main__':
    print('adapter listening on http://%s:%d model=%s' % (HOST, PORT, MODEL), flush=True)
    ThreadingHTTPServer((HOST, PORT), H).serve_forever()

