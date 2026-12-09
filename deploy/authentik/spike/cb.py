import http.server, urllib.parse
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        open('callback.log','a').write(self.path + "\n"); self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
    def do_POST(self):
        n=int(self.headers.get('Content-Length',0)); body=self.rfile.read(n).decode()
        open('backchannel.log','a').write(self.path + " " + body + "\n"); self.send_response(200); self.end_headers()
    def log_message(self,*a): pass
http.server.HTTPServer(("127.0.0.1",19700),H).serve_forever()
