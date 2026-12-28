#!/usr/bin/python3
# QSD5.423 (QC 677): every node keeps its own /TopStordata/TopStorglobal.log.
#   logmerge.py <node ip> <myhost>   send the last rows of this node's log to <node ip>
#   merge(text)                      (on that node) add the rows it does not have, in time order
import codecs, sys

LOG = '/TopStordata/TopStorglobal.log'
ROWS = 2000

def rowkey(line):
 # a row without its last field, the time it was written on this node
 return line.rsplit(' ', 1)[0]

def rowtime(line):
 last = line.rsplit(' ', 1)[-1]
 return int(last) if last.isdigit() else 0

def merge(text, path=LOG):
 try:
  with open(path, errors='replace') as f:
   mine = [l for l in f.read().split('\n') if l]
 except OSError:
  mine = []
 have = set(rowkey(l) for l in mine)
 new = [l for l in text.split('\n') if l and rowkey(l) not in have]
 if not new:
  return 0
 rows = sorted(mine+new, key=rowtime)       # stable: rows of one second keep their order
 with open(path, 'w') as f:
  f.write('\n'.join(rows)+'\n')
 return len(new)

def send(ip, myhost, path=LOG):
 from sendhost import sendhost
 with open(path, errors='replace') as f:
  text = ''.join(f.readlines()[-ROWS:])
 msg = {'req': 'logmerge', 'reply': [codecs.encode(text.encode(), 'hex').decode()]}
 sendhost(ip, str(msg), 'recvreply', myhost, logreq=str({'req': 'logmerge', 'reply': ['(log rows)']}))

if __name__ == '__main__':
 send(sys.argv[1], sys.argv[2])
