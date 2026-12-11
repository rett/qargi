#!/usr/bin/env python3
"""Pin of fixture Z14 of the check-record/1 conformance suite: the loopback interface is up inside a step.

A step runs it as `python3 "$GATE_PINS/lo.py"`. It binds a TCP socket to 127.0.0.1 port 0, connects to it, sends one byte over
the connection and reads it back, and exits 0. Any failure prints the reason on stderr and exits 1. Standard library only.
"""
import socket
import sys


def main():
    srv = cli = conn = None
    try:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        srv.settimeout(10)
        cli = socket.create_connection(srv.getsockname(), timeout=10)
        conn, _ = srv.accept()
        conn.settimeout(10)
        cli.sendall(b"x")
        got = conn.recv(1)
        if got != b"x":
            print("lo.py: read %r back over loopback, wanted b'x'" % got, file=sys.stderr)
            return 1
    except OSError as e:
        print("lo.py: loopback is not usable: %s" % e, file=sys.stderr)
        return 1
    finally:
        for s in (conn, cli, srv):
            if s is not None:
                s.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
