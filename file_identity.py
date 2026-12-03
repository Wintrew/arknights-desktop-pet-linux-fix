"""A self-certifying identity for one LAN session's mutually authenticated TLS connections."""
import base64
import hashlib
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile


def certificate_id(der):
    # The roaming protocol uses 32 hex digits for a device ID.
    return hashlib.sha256(der).hexdigest()[:32]


def generate_certificate(cert, key):
    if sys.platform == "darwin":
        # macOS ships LibreSSL. Use the system binary for both universal2 slices.
        result = subprocess.run(
            ["/usr/bin/openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
             "ec_paramgen_curve:prime256v1", "-sha256", "-nodes", "-subj", "/CN=DesktopPet",
             "-days", "3650", "-out", str(cert), "-keyout", str(key)],
            stdin=subprocess.DEVNULL, capture_output=True)
        if result.returncode:
            raise OSError("无法生成局域网文件传输证书")
        return

    from datetime import datetime, timedelta, timezone
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    private = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "DesktopPet")])
    now = datetime.now(timezone.utc)
    signed = (x509.CertificateBuilder().subject_name(name).issuer_name(name)
              .public_key(private.public_key()).serial_number(x509.random_serial_number())
              .not_valid_before(now - timedelta(days=1)).not_valid_after(now + timedelta(days=3650))
              .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
              .sign(private, hashes.SHA256()))
    cert.write_bytes(signed.public_bytes(serialization.Encoding.PEM))
    key.write_bytes(private.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))


class FileIdentity:
    def __init__(self):
        with tempfile.TemporaryDirectory() as directory:
            cert, key = Path(directory) / "cert.pem", Path(directory) / "key.pem"
            generate_certificate(cert, key)
            der = ssl.PEM_cert_to_DER_cert(cert.read_text(encoding="ascii"))
            self._chain = cert.read_bytes() + key.read_bytes()
        self.public = base64.b64encode(der).decode("ascii")
        self.id = certificate_id(der)

    def secure_socket(self, raw, peer_certificate, expected_id, *, server):
        """Return an authenticated TLS socket; raw stays usable to cancel a blocked handshake."""
        if not isinstance(peer_certificate, str):
            raise ValueError("对方未提供文件传输证书")
        der = base64.b64decode(peer_certificate, validate=True)
        if certificate_id(der) != expected_id:
            raise ValueError("接收设备身份已变化，请重新选择")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        if server:
            ctx.num_tickets = 0
        else:
            ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_REQUIRED
        ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
        ctx.load_verify_locations(cadata=der)
        # Python's SSLContext accepts local identity files by path only.
        with tempfile.TemporaryDirectory() as directory:
            chain = Path(directory) / "identity.pem"
            chain.write_bytes(self._chain)
            ctx.load_cert_chain(chain)
        channel = ctx.wrap_socket(raw.dup(), server_side=server)
        if channel.getpeercert(binary_form=True) != der:
            channel.close()
            raise ValueError("对端证书与所选设备不符")
        return channel
