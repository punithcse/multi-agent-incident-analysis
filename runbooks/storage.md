# Storage

## Disk volume full
Symptoms: writes fail with "no space left on device", or a disk or volume is full.
1. Run `df -h` and `df -i` to see whether space or inodes are exhausted, and on which volume.
2. Run `du -xsh` on the folders of that volume to find the largest ones. This only reads.
3. Check that log rotation is configured and running for the application writing the most.
4. Add space to the volume, or ask its owner which files may be moved to other storage.

## Disk volume nearly full
Symptoms: disk usage warning, or a volume is above its usage threshold but writes still work.
1. Check the usage trend to estimate when the volume will fill up.
2. Find which folders are growing fastest.
3. Agree on retention rules or extra capacity with the owner before the volume fills.
