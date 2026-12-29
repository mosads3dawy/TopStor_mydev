#!/bin/sh
# QC 699: sizevol/<pool>/<volume> (the size trend written by SnapshotCreateHourlytrend) stayed in etcd after the volume or
# its pool was deleted.  usage: sizevoldel.sh <leaderip> <pool> [<volume>]
export ETCDCTL_API=3
leaderip=$1
pool=$2
volume=$3
[ -z "$leaderip" ] || [ -z "$pool" ] && exit 1
leader=`docker exec etcdclient /TopStor/etcdgetlocal.py leader`
/pace/etcddel.py $leaderip sizevol/$pool/$volume --prefix
# a volume of a follower is recorded in that node's own etcd only: the followers delete it too (checksyncs, etcdonly)
opers="sizevol::$pool::`echo $volume | sed 's/_/:::/g'`"
stamp=`date +%s%N`
/pace/etcdput.py $leaderip sync/sizevol/Del_${opers}_--prefix/request sizevol_${stamp}
/pace/etcdput.py $leaderip sync/sizevol/Del_${opers}_--prefix/request/$leader sizevol_${stamp}
