# Memory

## Process killed for running out of memory
Symptoms: a worker, process or container was killed with "out of memory" or OOMKilled.
1. Confirm which process was killed, using the kernel log or the container's last state.
2. Compare memory use over time with the memory limit, looking for steady growth or a spike.
3. Check recent deployments, traffic and job sizes around the time of the failure.
4. After a person confirms, change the memory limit or add capacity, then watch memory use.
