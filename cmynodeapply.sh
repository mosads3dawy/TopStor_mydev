#!/bin/sh
# cmynodeapply.sh   put the changes of the cmynode profile on the live interface WITHOUT taking it down.
# QSD5.368 (test 3035, step 15136): 'nmcli conn up cmynode' re-activates bond0, the only network interface of the node:
# about 3 s with no address at all.  A home address change did that twice in a row, heartbeat.py on the follower found its
# own leader unreachable in that window and took over a live leader (split brain), and the volume address was not there
# when docker bound the share to it.  'device reapply' adds / removes the addresses and keeps the link and the others up.
# 'conn up' stays for the case that cmynode is not the active profile (or the reapply is refused).
# The caller holds /TopStordata/cmynode.lock.
dev=`nmcli -g GENERAL.DEVICES conn show cmynode 2>/dev/null | head -n 1 | cut -d, -f1`
if [ -n "$dev" ] && nmcli device reapply $dev; then
 exit 0
fi
nmcli conn up cmynode
