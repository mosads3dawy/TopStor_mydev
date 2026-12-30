#!/usr/bin/python3
import sys, subprocess
from logmsg import sendlog, initlog
from etcdput import etcdput as put
from etcdget import etcdget as get 
from etcddel import etcddel as dels
from time import time as stamp



def dosync(sync,  *args):
  global leaderip, leader
  dels(leaderip, 'sync',sync)
  put(leaderip, *args)
  put(leaderip, args[0]+'/'+leader,args[1])
  return

def syncuseroffline(stampit):
    dosync('useroffline_', 'sync/useroffline/add/request','useroffline_'+stampit)

def control(*argv):
    global leaderip, leader
    myhost = argv[0]
    leaderip = argv[2]
    user = argv[1]
    action = argv[3]
    pool = argv[4]
    disk = argv[5]
    exception = get(leaderip, 'offlinethis','--prefix')
    if pool in str(exception) and 'offline' in action:
        return
    stampit = str(stamp())
    cmdline='docker exec etcdclient /TopStor/etcdgetlocal.py leader'
    leader=subprocess.run(cmdline.split(),stdout=subprocess.PIPE).stdout.decode('utf-8').replace('\n','').replace(' ','')
    put(leaderip,'offlinethis/'+pool,disk)
    cmdline = ['zpool', action, pool, disk]
    print(' '.join(cmdline))
    result = subprocess.run(cmdline, capture_output=True)
    error = str(result.stderr.decode()).replace('\n\n','\n').split('\n')
    error = [i for i in error if i] 
    initlog(leaderip,myhost)
    # QC 634 (QSD5.408): the exit code decides: 'zpool online' of a disk that is no longer in the pool (the spare logic
    # had replaced it) exits 1 and prints nothing, and was logged as a success
    if result.returncode == 0:
        if (action == 'offline'):
            # QC 712: a disk the user offlined is not a spare.  selectspare put it back into its pool ~25 s after it had
            # replaced it (to even out the hosts), which undid the user's action.  Kept until the user onlines it.
            put(leaderip,'useroffline/'+disk, pool)
            syncuseroffline(stampit)
            sendlog('Dist8', 'info', user, disk)
        else:
            dels(leaderip,'useroffline/'+disk)
            syncuseroffline(stampit)
            dels(leaderip,'offlinethis/'+pool,disk)
            sendlog('Dist10', 'info', user, disk)
        dosync('offlinethis_', 'sync/offlinethis/add/request','offlinethis_'+stampit)
    else:
        if (action == 'offline'):
            dels(leaderip,'offlinethis/'+pool,disk)
            sendlog('Dist9', 'error', user, disk)
            dosync('offlinethis_', 'sync/offlinethis/add/request','offlinethis_'+stampit)
        else:
            # the user asked for the disk again, also when it has left the pool meanwhile: it may be used as a spare
            dels(leaderip,'useroffline/'+disk)
            syncuseroffline(stampit)
            sendlog('Dist11', 'error', user, disk)
            # a disk that left the pool cannot be onlined any more; a kept offlinethis would silently block later offlines
            status = subprocess.run(['zpool', 'status', pool], capture_output=True)
            if status.returncode == 0 and disk not in status.stdout.decode(errors='replace'):
                dels(leaderip,'offlinethis/'+pool,disk)
                dosync('offlinethis_', 'sync/offlinethis/add/request','offlinethis_'+stampit)
    
if __name__=='__main__':
    with open('/root/actionOnDisk','w') as f:
        f.write(' '.join(sys.argv[1:])+'\n')
    control(*sys.argv[1:])
