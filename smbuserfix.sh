#!/bin/sh
x=`echo $@ | awk '{print $1}'`
username=`echo $@ | awk '{print $2}'`
userpass=`echo $@ | awk '{print $3}'`
# QSD5.368 (test 3035): the samba database is kept on the node, so a new share container can serve the user at once.
# 'smbpasswd -x' before every '-a' removed him for the ~10 s a starting container needs for both (logins refused after
# every address change).  '-a' sets the password of an existing user too; only an entry with another unix uid (a user
# deleted and made again) is removed first.
have=`pdbedit -L -u $username 2>/dev/null | awk -F: -v u="$username" '$1==u {print $2}'`
if [ -n "$have" ] && [ "$have" != "`id -u $username 2>/dev/null`" ]; then
 smbpasswd -x $username
fi
( echo $userpass; echo $userpass) | smbpasswd -s -a $username || exit 1
smbpasswd -e $username
