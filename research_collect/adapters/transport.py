"""只连接已核验的 HTTPS 公网地址，不跟随跳转。"""
import http.client
import ipaddress
import socket
import ssl
from urllib.parse import urlsplit
from research_data.contracts import require, Rejected
from research_data.safety import checker


def download(url,agent):
    address=urlsplit(url)
    require(address.scheme=="https" and address.hostname and not address.username and address.port in (None,443))
    targets=socket.getaddrinfo(address.hostname,443,type=socket.SOCK_STREAM)
    require(targets and all(ipaddress.ip_address(t[4][0]).is_global for t in targets),"restricted")
    conn=http.client.HTTPSConnection(address.hostname,timeout=15)
    try:
        # 固定已校验 IP，证书仍按原域名核对。
        with socket.create_connection(targets[0][4][:2],timeout=15) as sock:
            conn.sock=ssl.create_default_context().wrap_socket(sock,server_hostname=address.hostname)
            conn.request("GET",address.path or "/",headers={"User-Agent":agent or "trading-hub/1.0"})
            response=conn.getresponse()
            require(response.status==200,"redirect_denied" if 300<=response.status<400 else "access_restricted")
            return response.read(checker().LIMIT+1)
    except http.client.HTTPException:
        raise Rejected("request_failed")
    finally:
        conn.close()
