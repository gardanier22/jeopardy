import socket


def lan_ip() -> str | None:
    """This computer's address on the home network (e.g. 192.168.1.23), if it has one.

    Uses a UDP 'connect', which picks the outgoing interface without sending any data.
    """
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
    except OSError:
        return None
    return None if ip.startswith("127.") else ip
