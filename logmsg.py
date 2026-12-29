#!/usr/bin/python3
import subprocess,sys, datetime
import json
from etcdgetlocalpy import etcdget as getlocal
from etcdgetpy import etcdget as get
from etcdput import etcdput as put 
from ast import literal_eval as mtuple
from sendhost import sendhost

leaderip = ''
myhsot = ''
def initlog(ldr,host):
    global leaderip, myhost
    leaderip = ldr
    myhost = host

# QC 707: the node events name the node by its alias (what the Nodes page shows), not by its host name
NODEEVENTS = ('Partst02', 'Partst05', 'Partsu01')

def nodealias(host):
 try:
  alias = str(get(leaderip, 'alias/'+host)[0]).replace('@', '').strip()
 except Exception:
  return host
 if alias in ('', '_1', '-1', 'None') or ' ' in alias or 'not reachable' in alias:
  return host
 return alias

def sendlog(*args):
 global leaderip, myhost
 z=[]
 knowns=[]
 dt=datetime.datetime.now().strftime("%m/%d/%Y")
 tm=datetime.datetime.now().strftime("%H:%M:%S")
 z=['/TopStor/logmsg2.sh', dt, tm, myhost ]
 for arg in args:
  z.append(arg)
 if len(args) > 3 and args[0] in NODEEVENTS:
  z[7] = nodealias(str(args[3]))
 knowninfo=get(leaderip, 'known','--prefix')
 # QSD5.423 (QC 677 step 6382): every node keeps its own log file and the standby got no rows ('known/' is empty on a
 # formed cluster), so the history was gone after a leader change.  Send each row to the ready followers too.
 try:
  lead=str(get(leaderip, 'leader')[0])
  sent=[str(k[1]) for k in knowninfo]+[leaderip]
  knowninfo=list(knowninfo)
  for k in get(leaderip, 'ready','--prefix'):
   if str(k[0]).startswith('ready/') and str(k[0]).split('/')[1] != lead and str(k[1]) not in sent:
    knowninfo.append(k)
    sent.append(str(k[1]))
 except Exception as e:
  print('sendlog: the ready nodes could not be read:', repr(e)[:120])
 for k in knowninfo:
  knowns.append(k[1])
 msg={'req': 'msg2', 'reply':z}
 put(leaderip, 'notification',' '.join(z))
 # QC 613: a failed bus publish (pika connection error on a busy node) raised out of sendlog and aborted the caller after the
 # success notification was already shown: Hostconfig logged Unlin1012 here BEFORE encrypting and storing the new password,
 # so the user saw 'Changing password' and an internal error and the password stayed unchanged.  A notification that cannot
 # be sent must not abort the operation: the failure is reported on stdout and the work (and the log keys below) go on.
 try:
  sendhost(leaderip, str(msg),'recvreply',myhost)
 except Exception as e:
  print('sendlog: bus publish to the leader failed:', repr(e)[:120])
 for k in knowninfo:
  try:
   sendhost(k[1], str(msg),'recvreply',myhost)
  except Exception as e:
   print('sendlog: bus publish to', k[1], 'failed:', repr(e)[:120])
  knowns.append(k[1])

 stamp=datetime.datetime.now().strftime("%s%f")
 logid=f"{myhost}_{stamp}"

 put(leaderip, f"sync/log/{logid}/request", f"log_{stamp}")
 put(leaderip, f"sync/log/{logid}/request/{myhost}", f"log_{stamp}")
 put(leaderip, f"log/{logid}", " ".join(z))

if __name__=='__main__':
 initlog(getlocal('leaderip')[0], getlocal('clusternode')[0])
 sendlog(*sys.argv[1:])
