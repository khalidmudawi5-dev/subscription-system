"""تشغيل واجهة البوابة عبر Waitress."""
from waitress import serve

from portal import config
from portal.web import create_app

config.utf8_console()
app = create_app()

if __name__ == "__main__":
    host, port = config.env("PORTAL_HOST", "127.0.0.1"), config.env_int("PORTAL_PORT", 8090, 1, 65535)
    print(f"البوابة تعمل على http://{host}:{port}", flush=True)
    serve(app, host=host, port=port, threads=8)
