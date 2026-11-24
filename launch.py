import threading
import webbrowser
from http.server import ThreadingHTTPServer
from urllib.request import urlopen
from app import Handler, PORT

url = f"http://127.0.0.1:{PORT}"
try:
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
except OSError:
    import json
    try:
        with urlopen(url+"/api/settings",timeout=1) as response:
            settings=json.load(response)
        if "ai_ready" not in settings or "styles" not in settings:
            raise ValueError()
    except Exception:
        raise SystemExit("Port is occupied. Set STANEAI_PORT to a free port and retry.")
    webbrowser.open(url)
else:
    print("StaneAI Name Finder is running at "+url+" Â· Press Ctrl+C to stop.",flush=True)
    threading.Timer(.4,webbrowser.open,args=(url,)).start()
    with server: server.serve_forever()
