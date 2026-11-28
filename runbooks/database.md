# Database

## Connection timeouts
Symptoms: the application times out while connecting to the database.
1. Check that the database is up and reachable from the application host.
2. Compare current connections with the database's connection limit.
3. Check database CPU, locks and slow queries at the time of the errors.
4. Check application metrics to see whether time is lost waiting for a pooled connection.

## Connection pool nearly full
Symptoms: the database connection pool is almost fully used, or requests wait for a connection.
1. Check active, idle and waiting connections in the pool.
2. List long-running queries and transactions that are holding connections. This only reads.
3. Check recent traffic and deployments for new load or connections that are not returned.
4. Review the pool size against the database's connection limit before changing it.
