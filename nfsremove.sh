#!/bin/sh
cd /TopStor
export ETCDCTL_API=3
enpdev='enp0s8'
leaderip=`echo $@ | awk '{print $1}'`
pool=`echo $@ | awk '{print $2}'`
vol=`echo $@ | awk '{print $3}'`
volip=`echo $@ | awk '{print $4}'`
volsubnet=`echo $@ | awk '{print $5}'`
vtype=`echo $@ | awk '{print $6}'`
echo $@ > /root/`basename "$0"`

docker exec etcdclient /TopStor/logqueue.py `basename "$0"` running $userreq
# QSD5.364: take the exports file away FIRST. VolumeCheck.py nfs() writes the etcd record back from the exports file when the
# record is missing; with the record deleted before the file, a pass in between resurrected the record and nfsnew.sh put the
# address on cmynode again after the volume was gone (test 646 step 6).
rm -rf /$pool/exports.${vol}
/TopStor/etcddel.py $leaderip vol $vol
/TopStor/etcddel.py $leaderip replivol $vol
/TopStor/etcddel.py $leaderip size $vol 
/TopStor/etcddel.py $leaderip tenant $vol 
#/TopStor/deltolocal.py size $vol 
#/TopStor/deltolocal.py vol $vol 
# QSD5.352 r8 (validator r7 N1): the volume's schedule records first (and a Snapperiod sync), then this node's lines
/TopStor/snapperioddel.sh $leaderip $pool $vol
/TopStor/crondelete $vol $pool    # r9 (validator r8 R2): pool-anchored
rm -rf /TopStordata/exports.${volip}.new
rm -rf /TopStor/exports.${vol}
echo vol = $vol
resname=$vtype'-'$volip
docker  rm -f $resname 
echo rm -rf /$pool/user_$vol
rm -rf /$pool/user_$vol
rm -rf /$pool/group_$vol
/TopStor/etcddel.py $leaderip vol $vol 
/TopStor/etcddel.py $leaderip replivol $vol
# QSD5.351: any prefix, the live interface too, and only when no other volume of this node has the address
/TopStor/rmvoladdr.sh ${volip} ${volsubnet:-24} $pool/$vol
#/pace/VolumeCheck.py $leaderip `hostname`
docker exec etcdclient /TopStor/logqueue.py `basename "$0"` finish $userreq
