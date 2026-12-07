from __future__ import annotations

from enum import Enum


class LockOperation(str, Enum):
    Shared = "shared"
    Exclusive = "exclusive"
    SharedNonBlocking = "shared_non_blocking"
    ExclusiveNonBlocking = "exclusive_non_blocking"


class CryptoMethod(str, Enum):
    TlsClient = "tls_client"
    TlsServer = "tls_server"
    TlsAnyClient = "tls_any_client"
    TlsAnyServer = "tls_any_server"
    TlsV12Client = "tls_v1_2_client"
    TlsV12Server = "tls_v1_2_server"
    TlsV13Client = "tls_v1_3_client"
    TlsV13Server = "tls_v1_3_server"
