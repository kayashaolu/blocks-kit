"""For the tests: a proxy in front of a program, as Render's front door or a phone's network is. It can go silent: the
connections stay open, both ends believe in them, and nothing passes. With TLS it speaks https to those who come."""
import os
import selectors
import shutil
import socket
import ssl
import subprocess
import threading


def certificate(folder):
    """A certificate for 127.0.0.1, and a file that trusts it beside all the authorities this machine trusts: a program
    given it as SSL_CERT_FILE loads as much as it would in the cloud. (certificate, key, trusted), or None without openssl."""
    if not shutil.which("openssl"):
        return None
    cert, key, trusted = (os.path.join(folder, name) for name in ("cert.pem", "key.pem", "trusted.pem"))
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=127.0.0.1",
                    "-addext", "subjectAltName=IP:127.0.0.1", "-keyout", key, "-out", cert], check=True, capture_output=True)
    usual = ssl.get_default_verify_paths().cafile
    with open(trusted, "w") as out:
        for path in (cert, usual):
            if path and os.path.exists(path):
                with open(path) as f:
                    out.write(f.read())
    return cert, key, trusted


class Proxy:
    def __init__(self, to, tls=None):
        """to: "host:port". tls: (certificate, key) to speak https."""
        host, _, port = to.rpartition(":")
        self.to, self.connections, self.silent = (host, int(port)), 0, set()
        self.context = None
        if tls:
            self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.context.load_cert_chain(*tls)
        self._open, self._quiet, self._pairs = True, False, []
        self.door = socket.create_server(("127.0.0.1", 0), backlog=500)
        self.address = f"127.0.0.1:{self.door.getsockname()[1]}"
        self.url = ("https://" if tls else "http://") + self.address
        threading.Thread(target=self._take, daemon=True).start()

    def go_silent(self):
        """The connections that are open now pass nothing more, and are not closed. New ones too, until speak()."""
        self._quiet = True
        self.silent.update(self._pairs)

    def speak(self):
        """New connections are passed on again. Those that went silent stay silent, as on a network that changed."""
        self._quiet = False

    def _take(self):
        while self._open:
            try:
                near, _ = self.door.accept()
            except OSError:
                return
            self.connections += 1
            threading.Thread(target=self._pass, args=(near,), daemon=True).start()

    def _pass(self, near):
        me = threading.current_thread()
        self._pairs.append(me)
        if self._quiet:
            self.silent.add(me)
        far = None
        try:
            if self.context:
                near = self.context.wrap_socket(near, server_side=True)
            far = socket.create_connection(self.to)
            with selectors.DefaultSelector() as both:
                both.register(near, selectors.EVENT_READ, far)
                both.register(far, selectors.EVENT_READ, near)
                while self._open:
                    for key, _ in both.select(0.2):
                        data = key.fileobj.recv(65536)
                        while self.context and key.fileobj is near and near.pending():
                            data += near.recv(65536)
                        if me in self.silent:
                            if not data:                   # an end is not passed on either
                                both.unregister(key.fileobj)
                                if not both.get_map():
                                    return
                            continue
                        if not data:
                            return
                        key.data.sendall(data)
        except OSError:
            pass
        finally:
            for one in (near, far):
                if one:
                    one.close()

    def close(self):
        self._open = False
        self.door.close()
