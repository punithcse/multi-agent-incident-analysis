# Network

## Upstream service unreachable
Symptoms: connection refused, upstream unreachable, or 502, 503 or 504 errors from a dependency.
1. Check the health and recent deployments of the upstream service.
2. Test name resolution and the connection to its port from the calling host.
3. Check load balancer health checks and recent network rule changes.
4. Check whether retries from callers are adding load to the upstream service.

## Certificate error
Symptoms: TLS handshake fails, or a certificate has expired or is not trusted.
1. Read the certificate's expiry date, names and issuer from the failing endpoint.
2. Check that the full certificate chain is served and trusted by the caller.
3. Ask the certificate owner to issue or deploy a valid certificate.
