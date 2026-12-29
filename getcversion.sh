#!/usr/bin/sh
cd /TopStor/
echo $@ > /root/getcversion
leaderip=`echo $@ | awk '{print $1}'`
leader=`echo $@ | awk '{print $2}'`
myhost=`echo $@ | awk '{print $3}'`
checksync=`echo $@ | awk '{print $4}'`
version=`git branch | grep '*' | awk '{print $2}'`
commit=`git show --abbrev-commit | grep commit | head -1 | awk '{print $2}'`
echo /TopStor/etcdput.py $leaderip cversion/$myhost $version-$commit
/TopStor/etcdput.py $leaderip cversion/$myhost $version-$commit
# QSD5.424 (QC 678): a follower's own etcd gets its new version too
if [ "$leader" != "$myhost" ]; then
	myip=`/TopStor/etcdget.py $leaderip ActivePartners/$myhost`
	echo "$myip" | grep -q '\.' && /TopStor/etcdput.py $myip cversion/$myhost $version-$commit
fi
echo h$checksync | grep schecksync
if [ $? -ne 0 ];
then
	oldversion=`/TopStor/etcdget.py $leaderip cversion/$myhost`
	echo $oldversion | grep $version-$commit
	if [ $? -ne 0 ];
	then
		echo asking to sync
		stamp=`date +%s`
		./etcdput.py $leaderip sync/cversion/_____/request/$leader cversion_$stamp 
		./etcdput.py $leaderip sync/cversion/_____/request cversion_$stamp 
	fi
fi
