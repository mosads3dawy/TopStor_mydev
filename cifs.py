#!/usr/bin/python3
import sys, os, subprocess, datetime, fcntl, hashlib
from logqueue import queuethis, initqueue
from etcdgetpy import etcdget as get
from sendhost import sendhost
from time import sleep, time


_cifslock = None


def serving(etcdip, pool, ipaddr, ipsubnet, vtype):
    # QSD5.368 (test 3035): True when the share container of this address already serves exactly what a new start would
    # serve: it runs, the address is on an interface with this prefix, it mounts exactly the datasets of the active
    # volumes of the address and its smb config is the concatenation of their share files.  After an address change
    # VolumeCheck saw the home dirty while VolumeChangeHOME was still working, both ran cifs.py, and the second run
    # removed the healthy container and started the same one again (a second outage of ~20 s).  Domain shares
    # (CIFS_<domain>) build their config inside the container: never skipped.  Any doubt or error = False (start).
    if '_' in vtype:
        return False
    resname = vtype+'-'+ipaddr
    def out(*cmd):
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
        return r.returncode, r.stdout.decode()
    try:
        if not out('docker','ps','-q','-f','name=^'+resname+'$')[1].strip():
            return False
        if ipaddr+'/'+str(ipsubnet) not in out('ip','-o','-4','addr','show')[1].split():
            return False
        want, config = set(), ''
        for vol in get(etcdip,'volume','/'+ipaddr+'/'):
            if 'active' not in str(vol) or vtype not in str(vol):
                continue
            leftvol = vol[0].split('/')[4]
            if out('zfs','list','-H','-o','name',pool+'/'+leftvol)[0] != 0:
                continue
            want.add('/'+pool+'/'+leftvol)
            with open('/'+pool+'/smb.'+leftvol) as fvol:
                config += fvol.read()
        mounts = out('docker','inspect','-f','{{range .Mounts}}{{.Source}}{{println}}{{end}}',resname)[1].split()
        have = set(x for x in mounts if x.startswith('/pdhc'))
        if not want or want != have:
            return False
        rc, running = out('docker','exec',resname,'cat','/config/smb.conf')
        return rc == 0 and running == config
    except Exception as e:
        print('serving check', resname, e)
        return False

def userok(resname, username):
    # the user is in the samba database of the share and enabled ('smbpasswd -a' that did not finish leaves it disabled)
    check = subprocess.run(['docker','exec',resname,'pdbedit','-L','-v','-u',username],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    flags = [ l for l in check.stdout.decode(errors='replace').splitlines() if l.startswith('Account Flags') ]
    return check.returncode == 0 and len(flags) > 0 and 'D' not in flags[0].split(':',1)[1]

def setpasswords(etcdip, resname, vtype, onlymissing=False):
    # onlymissing: the share was not restarted.  A user who can log in is left alone (smbuserfix.sh deletes and adds the
    # user again: a login in that moment is refused)
    if '_' in vtype:
        return
    # the script that sets a user's samba password inside the share container; UnixAddUser_sync copies it, but the
    # node that created the users (the leader runs UnixAddUser) never ran that, so a share created later found no file
    subprocess.run(['cp','-f','/TopStor/smbuserfix.sh','/etc/smbuserfix.sh'],stdout=subprocess.PIPE)
    users=get(etcdip,'usershash','--prefix')
    # QSD5.350: skip admin by its exact key ('admin' not in x[0] was a substring test: it-admin, admin-ops ... got no
    # samba password in a share container started later, so after a password change plus a take-over the OLD CIFS
    # password still worked there); a '_1' answer (etcd not reachable) is not a user
    users=[x for x in users if isinstance(x, tuple) and len(x) == 2 and x[0].startswith('usershash/') and x[0] != 'usershash/admin' ]
    for user in users:
        username = user[0].split('/')[1]
        if onlymissing and userok(resname, username):
            continue
        cmdline = '/TopStor/decthis.sh '+username+' '+user[1]
        passwd = subprocess.run(cmdline.split(),stdout=subprocess.PIPE).stdout.decode().split('_result')[1]
        # the share container is started in the background: its samba database may not answer yet, so the password is
        # set again until the user is in it (up to ~3 min; two shares created together take longer)
        for attempt in range(75):
            if not subprocess.run(['docker','ps','-q','-f','name=^'+resname+'$'],stdout=subprocess.PIPE).stdout.decode().strip():
                print('share container is gone, password of', username, 'not set')
                break
            cmdline = 'docker exec '+resname+' /hostetc/smbuserfix.sh x '+username+' '+passwd
            fixed = subprocess.run(cmdline.split(),stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            if fixed.returncode == 0 and userok(resname, username):
                break
            sleep(2)


def volnames(vols):
    # <pool>/<volume> of the records (the host part of the key changes with a take over)
    return sorted(set('/'.join(str(x[0]).split('/')[3:5]) for x in vols))

def droporphan(etcdip, resname, ipaddr, ipsubnet):
    # QSD5.369 (test 3039): a start that gives up leaves no share container and no address behind when no active volume
    # of any type is left on the address (rmvoladdr.sh keeps the address while a dataset still has it).  An etcd that
    # does not answer looks like 'no volume' too: asked for the leader first, and nothing is removed without an answer.
    if '_1' in str(get(etcdip,'leader')) or any('active' in str(x) for x in get(etcdip,'volume','/'+ipaddr+'/')):
        return
    subprocess.run(['docker','rm','-f',resname],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    subprocess.run(['rm','-rf','/TopStordata/smb.'+ipaddr,'/TopStordata/tempsmb.'+ipaddr],stdout=subprocess.PIPE)
    subprocess.run(['/TopStor/rmvoladdr.sh',ipaddr,str(ipsubnet)],stdout=subprocess.PIPE)

def passwordsunlocked(etcdip, resname, ipaddr, vtype, onlymissing=False):
    # QSD5.369: setting the passwords can take minutes; a delete must not wait for it on the address lock.  The address
    # lock is released first (never held while waiting here), one password run per address at a time on its own lock.
    fcntl.flock(_cifslock, fcntl.LOCK_UN)
    with open('/TopStordata/cifs.'+ipaddr+'.pw.lock','w') as pwlock:
        fcntl.flock(pwlock, fcntl.LOCK_EX)
        setpasswords(etcdip, resname, vtype, onlymissing)

# QC 649 / 15247: a domain share whose join fails (wrong AD admin name or password) was reported as created, the reason
# was nowhere, and VolumeCheck started the container again and again (one more wrong login at the AD each time).
JOINCODES = {'adminpasserror': 'CIFS1041', 'ADservererror': 'CIFS1042', 'ADnameerror': 'CIFS1043'}
# seconds before the same shares with the same domain data are tried again: a wrong password waits long (account lockout),
# a server that was not reached may be back soon
JOINFAILTTL = {'adminpasserror': 3600, 'ADservererror': 300, 'ADnameerror': 300}

def joinfile(resname):
    return '/TopStordata/joinfail.'+resname

def joinhash(keys, args):
    return hashlib.sha256(repr((keys, list(args[:5]))).encode()).hexdigest()

def joinfailed(resname, keys, args):
    # True: these shares with this domain data failed the join a short while ago: not tried again yet
    try:
        with open(joinfile(resname)) as f:
            lines = f.read().split('\n')
        return lines[0] == joinhash(keys, args) and time() - os.path.getmtime(joinfile(resname)) < JOINFAILTTL[lines[2]]
    except (OSError, IndexError, KeyError):
        return False

def joinresult(resname, wait=150):
    # the status (getdomvolstatus.sh) of a join that gave up, '' when the join succeeded or nothing can be said. The
    # container runs sssd before the last join step, so 'sssd is running' alone does not mean the join worked.
    for attempt in range(wait//3):
        res = subprocess.run(['docker','logs',resname],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        out = res.stdout.decode(errors='replace')
        if any(x in out for x in ('Failed to join domain', 'Failed to join the domain', "Couldn't join realm", 'No such realm found')):
            status = subprocess.run(['/TopStor/getdomvolstatus.sh',resname.split('-')[-1],'CIFS_'],stdout=subprocess.PIPE).stdout.decode().split('_result')
            if len(status) > 1 and status[1] in JOINCODES:
                return status[1]
        elif res.returncode != 0 or "Joined '" in out:
            return ''
        sleep(3)
    return ''

def checkjoin(resname, keys, args, ipaddr, ipsubnet):
    # False: the join failed; the container is removed and the user is told why
    status = joinresult(resname)
    if not status:
        if os.path.exists(joinfile(resname)):
            os.remove(joinfile(resname))
        return True
    subprocess.run(['docker','rm','-f',resname],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    # QSD5.410 (QC 649 / 6225): nothing serves the address, so it is taken off this node.  The failed shares' own datasets
    # still name it (the records stay, to be corrected or deleted), so they do not count as users of the address.
    subprocess.run(['/TopStor/rmvoladdr.sh',ipaddr,str(ipsubnet),','.join(keys)],stdout=subprocess.PIPE)
    with open(joinfile(resname),'w') as f:
        f.write(joinhash(keys, args)+'\n'+' '.join(keys)+'\n'+status+'\n')
    for key in keys:
        subprocess.run(['docker','exec','etcdclient','/TopStor/logmsg.py',JOINCODES[status],'error','system',key,args[0]],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        with open('/root/domjoin.log','a') as f:
            f.write(str(datetime.datetime.now())+' '+key+' '+args[0]+' '+status+' '+JOINCODES[status]+'\n')
    return False

def create(leader, leaderip, myhost, myhostip, etcdip, pool, name, ipaddr, ipsubnet, vtype,*args):
    # QSD5.327: after a take over the activation script and VolumeCheck both start cifs.py for the same address. Each run
    # starts with rm -rf of /TopStordata/smb.<ip> and tempsmb.<ip>, so one run deleted the config of the other and docker
    # bind-mounted the missing file as an empty DIRECTORY: the share container ran without any share (BAD_NETWORK_NAME)
    # and nobody repaired it. One run per address at a time; the lock is released when the process ends.
    global _cifslock
    _cifslock = open('/TopStordata/cifs.'+ipaddr+'.lock','w')
    fcntl.flock(_cifslock, fcntl.LOCK_EX)
    volsip = get(etcdip,'volume','/'+ipaddr+'/')
    volsip = [ x for x in volsip if 'active' in str(x) ]
    nodesip = get(etcdip, 'Active','/'+ipaddr+'/') 
    notsametype = [ x for x in volsip if vtype not in str(x) ]
    if (len(nodesip) > 0 and 'Active' in str(nodesip))or len(notsametype) > 0:
        print('ipaddr',ipaddr)
        print('nodesip',len(nodesip), nodesip)
        print('nodtsametype',len(notsametype), notsametype)
        print(' the ip address is in use ')
        return
    resname = vtype+'-'+ipaddr
    if serving(etcdip, pool, ipaddr, ipsubnet, vtype):
        print('already served as wanted, not restarted', resname)
        with open('/root/cifsrun.log','a') as flog:
            flog.write(str(datetime.datetime.now())+' '+resname+' already serves these volumes: not restarted\n')
        passwordsunlocked(etcdip, resname, ipaddr, vtype, onlymissing=True)
        return
    # QSD5.352 r9b (validator r9 V1): the active records of this address and type that this run starts (stale records
    # included: they are skipped below, but they do not change while the share starts)
    startkeys = volnames(x for x in volsip if x not in notsametype)
    domainshare = vtype.startswith('CIFS_') and len(args) >= 5
    if domainshare and joinfailed(resname, startkeys, args):
        print('the domain join of these shares failed, not tried again yet with the same data', resname)
        return
    cmdline='rm -rf /TopStordata/tempsmb.'+ipaddr
    subprocess.run(cmdline.split(),stdout=subprocess.PIPE)  
    cmdline='rm -rf /TopStordata/smb.'+ipaddr
    subprocess.run(cmdline.split(),stdout=subprocess.PIPE)  
    mounts =''
    # right after a take over this runs while the pool is still being imported: the volume's dataset is not mounted and
    # /<pool>/smb.<volume> is not readable yet. Reading it then (the error was skipped) gave an empty smb config and a
    # share container without any share, and nothing retried. Wait for the dataset; if it never comes, start nothing:
    # the volume stays dirty and the next volume check starts it again.
    staleskip = []
    for vol in volsip:
        if vol in notsametype:
           continue
        leftvol = vol[0].split('/')[4]
        # QSD5.329: a stale volume record (the user and its dataset are gone, the etcd record stayed) waited 180 s per run
        # and the share of the address was never started. No dataset at all = nothing to wait for and nothing to share.
        exist = subprocess.run(['zfs','list','-H','-o','name',pool+'/'+leftvol],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        poolok = subprocess.run(['zfs','list','-H','-o','name',pool],stdout=subprocess.PIPE,stderr=subprocess.PIPE).returncode == 0
        if exist.returncode != 0 and poolok:
            print('stale volume record, dataset missing, skipped', pool, leftvol)
            staleskip.append(vol)
            continue
        for attempt in range(90):
            mounted = subprocess.run(['zfs','list','-H','-o','mounted',pool+'/'+leftvol],stdout=subprocess.PIPE,stderr=subprocess.PIPE).stdout.decode().strip()
            if mounted == 'yes' and os.path.exists('/'+pool+'/smb.'+leftvol):
                break
            sleep(2)
        else:
            print('pool volume not mounted yet, not starting the share', pool, leftvol)
            return
    volsip = [ x for x in volsip if x not in staleskip ]
    for vol in volsip:
        if vol in notsametype:
           continue
        leftvol = vol[0].split('/')[4]
        mounts += '-v/'+pool+'/'+leftvol+':/'+pool+'/'+leftvol+':rw'
        with open('/TopStordata/tempsmb.'+ipaddr,'a') as fip:
            try:
                with open('/'+pool+'/smb.'+leftvol, 'r') as fvol:
                    fip.write(fvol.read())
            except:
               continue 
    # a leftover DIRECTORY (docker creates one for a missing bind-mount source) makes cp copy INTO it
    subprocess.run(['rm','-rf','/TopStordata/smb.'+ipaddr],stdout=subprocess.PIPE)
    cmdline = 'cp /TopStordata/tempsmb.'+ipaddr+' /TopStordata/smb.'+ipaddr
    subprocess.run(cmdline.split(),stdout=subprocess.PIPE)  
    if not os.path.isfile('/TopStordata/smb.'+ipaddr) or os.path.getsize('/TopStordata/smb.'+ipaddr) == 0:
        print('no share config for', ipaddr, 'volumes found:', len(volsip), 'not starting an empty share container')
        return
    if '_' not in vtype:
        cmdline = 'cp /TopStor/VolumeCIFSupdate.sh /etc/'
        subprocess.run(cmdline.split(),stdout=subprocess.PIPE)  
    print('hihihihi')
    print('cmd: '+'/TopStor/cifs.sh '+resname+' '+mounts+' '+ipaddr+' '+ipsubnet+' '+vtype+' '+" ".join(args))
    print('end of cmd')
    cmdline = '/TopStor/cifs.sh '+resname+' '+mounts+' '+ipaddr+' '+ipsubnet+' '+vtype+' '+" ".join(args)
    # the share container can die within seconds of its start (docker --rm then removes it and its logs): after the second
    # take over of a test the container was created, found "not running" 2 s later and nobody started it again -- the
    # password loop below then ran for minutes against a container that did not exist, and VolumeCheck (which waits for
    # this script) could not repair anything.  Start it again until it stays up; keep the output of every try.
    running = False
    for attempt in range(5):
        # r9b (validator r9 V1), QSD5.369 (test 3039): the records were read before the waits above (and, for a further try,
        # the container is gone).  Removers (cifsremove.sh, volbusyfree.sh) take this address's lock; a change or disable
        # does not.  Every try, the first one too, starts only while the address still has the volumes this run read;
        # otherwise the caller / the next VolumeCheck pass decides.  An unreadable registry ('_1') also stops here.
        nowv = [ x for x in get(etcdip,'volume','/'+ipaddr+'/') if 'active' in str(x) and vtype in str(x) ]
        if volnames(nowv) != startkeys:
            print('the volumes of', ipaddr, 'changed while the share was starting: left to VolumeCheck')
            with open('/root/cifsrun.log','a') as flog:
                flog.write(str(datetime.datetime.now())+' '+resname+' stopped: the volumes of '+ipaddr+' changed while the share was starting\n')
            droporphan(etcdip, resname, ipaddr, ipsubnet)
            return
        res = subprocess.run(cmdline.split(),stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        with open('/root/cifsrun.log','a') as flog:
            flog.write(str(datetime.datetime.now())+' '+resname+' try '+str(attempt)+'\n'+res.stdout.decode()[-1500:]+'\n')
        sleep(8)
        up = subprocess.run(['docker','ps','-q','-f','name=^'+resname+'$'],stdout=subprocess.PIPE).stdout.decode().strip()
        if up:
            running = True
            break
    if not running:
        print('share container did not stay up after 5 tries, see /root/cifsrun.log', resname)
        droporphan(etcdip, resname, ipaddr, ipsubnet)
        return
    if domainshare and not checkjoin(resname, startkeys, args, ipaddr, ipsubnet):
        return
    passwordsunlocked(etcdip, resname, ipaddr, vtype)
            
    print(mounts)
    return
    #if len(checkipaddr1) != 0 or len :

 

if __name__=='__main__':
 # cifs.py serving <etcdip> <pool> <ip> <subnet> <type>: exit 0 = the share of the address needs no restart
 if sys.argv[1] == 'serving':
  sys.exit(0 if serving(*sys.argv[2:7]) else 1)
 leader = sys.argv[1]
 leaderip = sys.argv[2]
 myhost = sys.argv[3]
 myhostip = sys.argv[4]
 etcdip = sys.argv[5]
 pool = sys.argv[6]
 name = sys.argv[7]
 ipaddr = sys.argv[8]
 ipsubnet = sys.argv[9]
 vtype = sys.argv[10]
 initqueue(leaderip, myhost)
 with open('/root/cifspytmp','w') as f:
  f.write(str(sys.argv))
 create(leader, leaderip, myhost, myhostip, etcdip, pool, name, ipaddr, ipsubnet, vtype,*sys.argv[11:])
